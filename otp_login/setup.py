# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

"""Install-time initialization and post-install diagnostics for otp_login.

IMPORTANT: diagnostics in this module are invoked via `bench execute`
(`bench --site <site> execute otp_login.setup.run_diagnostics`), never via
`bench console`. Piping multi-line code through the IPython console has
previously silently skipped loop bodies on another app in this project and
produced a false "pass" -- `bench execute` runs the function directly with no
such risk.
"""

import json
import sys

import frappe
from frappe.utils import now_datetime

#: A documented, reserved test value. Never issue this to a real user.
#: Used only to prove the live HTTP self-test exercises the "unregistered
#: number" code path without ever touching a real account -- its absence
#: from both supported identifier fields is verified at runtime (never
#: assumed) before it's used in a request.
DIAG_TEST_MOBILE_NO = "9999999999"

#: RFC 5737 TEST-NET-3 addresses -- reserved for documentation/testing,
#: never real routable client IPs. Used only to probe whether this
#: deployment's request-IP resolution trusts a caller-supplied
#: X-Forwarded-For header from the public path.
_SPOOF_IP_A = "203.0.113.5"
_SPOOF_IP_B = "203.0.113.9"


def _check(name, status, category, detail):
	return {"name": name, "status": status, "category": category, "detail": detail}


def _check_doctypes_exist():
	# "WhatsApp OTP Settings" is a Single -- it never gets its own table (data
	# lives in the shared tabSingles table), so table_exists() would always
	# report it missing. Check Single-ness via the DocType metadata row
	# instead; the two real tables still use table_exists().
	missing = []
	if not frappe.db.exists("DocType", "WhatsApp OTP Settings"):
		missing.append("WhatsApp OTP Settings")
	for dt in ("WhatsApp OTP Log", "WhatsApp OTP Parameter"):
		if not frappe.db.table_exists(dt):
			missing.append(dt)
	if missing:
		return _check("doctypes_exist", "FAIL", "APP", f"Missing: {', '.join(missing)}")
	return _check("doctypes_exist", "PASS", "APP", "All three doctypes exist")


def _check_channels_configured(settings):
	"""Replaces the old gateway-only check now that email is a second,
	independent channel. Each enabled channel is checked separately so a
	FAIL names exactly which one still needs configuring."""
	if not settings.enable_whatsapp_otp and not settings.enable_email_otp:
		return _check(
			"channels_configured",
			"FAIL",
			"CONFIG",
			"Neither WhatsApp nor Email OTP is enabled -- an OTP can never be delivered. "
			"This should be impossible to save via the Desk (Settings.validate() blocks it); "
			"if you see this, the Settings row was written some other way.",
		)

	problems = []
	if settings.enable_whatsapp_otp and not settings.gateway_url:
		problems.append("WhatsApp is enabled but Gateway URL is blank")
	if settings.enable_email_otp:
		has_explicit = bool(settings.email_account)
		has_default = bool(
			frappe.db.get_value("Email Account", {"enable_outgoing": 1, "default_outgoing": 1}, "name")
		)
		if not has_explicit and not has_default:
			problems.append(
				"Email OTP is enabled, but no Email Account is set and no default outgoing "
				"Email Account exists on this site"
			)

	if problems:
		return _check(
			"channels_configured",
			"FAIL",
			"CONFIG",
			"; ".join(problems) + " -- normal right after a fresh install, configure before OTPs can send",
		)
	return _check(
		"channels_configured",
		"PASS",
		"CONFIG",
		f"Enabled channel(s) fully configured: "
		f"{', '.join(c for c, on in (('WhatsApp', settings.enable_whatsapp_otp), ('Email', settings.enable_email_otp)) if on)}",
	)


def _check_redis():
	probe_key = "otp_login:diag:ping"
	try:
		frappe.cache().set_value(probe_key, "pong", expires_in_sec=10)
		value = frappe.cache().get_value(probe_key)
	except Exception as e:
		return _check("redis_roundtrip", "FAIL", "INFRA", f"Redis error: {e}")
	if value == "pong":
		return _check("redis_roundtrip", "PASS", "INFRA", "Redis set/get round-trip succeeded")
	return _check("redis_roundtrip", "FAIL", "INFRA", f"Redis round-trip returned unexpected value: {value!r}")


def _check_scheduler():
	from frappe.utils.scheduler import is_scheduler_inactive

	if is_scheduler_inactive():
		return _check(
			"scheduler_active",
			"FAIL",
			"INFRA",
			"Scheduler is inactive -- daily log cleanup will not run. "
			"Fresh sites have this off by default: bench --site <site> enable-scheduler",
		)
	return _check("scheduler_active", "PASS", "INFRA", "Scheduler is active")


def _check_app_registered():
	if "otp_login" not in frappe.get_installed_apps():
		return _check("app_registered", "FAIL", "APP", "otp_login is not in the site's installed-apps list")
	daily_jobs = frappe.get_hooks("scheduler_events").get("daily", [])
	if "otp_login.otp_log.delete_old_logs" not in daily_jobs:
		return _check(
			"app_registered",
			"FAIL",
			"APP",
			"otp_login installed, but its daily cleanup job is not registered in scheduler_events",
		)
	return _check("app_registered", "PASS", "APP", "App and its scheduled job are registered")


def _reserved_test_number_is_safe():
	"""True only if DIAG_TEST_MOBILE_NO is not a real, registered identity on
	either supported identifier field -- checked live, never assumed."""
	for field in ("mobile_no", "phone"):
		hit = frappe.db.sql(
			f"""
			select name from tabUser
			where enabled = 1
			  and right(
				replace(replace(replace(replace({field}, ' ', ''), '-', ''), '(', ''), ')', ''),
				10
			  ) = %s
			limit 1
			""",
			(DIAG_TEST_MOBILE_NO,),
		)
		if hit:
			return False
	return True


def _check_http_self_test(whatsapp_configured: bool):
	"""Only ever exercises the WhatsApp path with a live HTTP call, using the
	reserved test number -- deliberately NOT extended to send a real test
	email, since there's no equivalent "reserved, guaranteed-safe" email
	address to target without either skipping the real send path or risking
	a message landing in a real inbox."""
	if not whatsapp_configured:
		return _check(
			"http_self_test", "NOT_RUN", "INTEGRATION", "Skipped -- WhatsApp is not enabled/configured"
		)

	if not _reserved_test_number_is_safe():
		return _check(
			"http_self_test",
			"BLOCKED",
			"INTEGRATION",
			f"Cannot safely run: the reserved test number {DIAG_TEST_MOBILE_NO} is registered "
			"to a real User on this site. Choose a different reserved value for this deployment.",
		)

	import requests

	url = frappe.utils.get_url("/api/method/otp_login.api.request_otp")
	try:
		resp = requests.post(url, data={"mobile_no": DIAG_TEST_MOBILE_NO}, timeout=15)
	except Exception as e:
		return _check("http_self_test", "BLOCKED", "INTEGRATION", f"Request to {url} failed: {e}")

	expected = "If this is registered, an OTP has been sent."
	try:
		# frappe.whitelist responses wrap the return value under "message";
		# request_otp's own return is itself {"message": "..."}, so the real
		# string is nested two levels deep: {"message": {"message": "..."}}.
		message = resp.json().get("message", {}).get("message")
	except Exception:
		message = None

	if resp.status_code == 200 and message == expected:
		return _check(
			"http_self_test",
			"PASS",
			"INTEGRATION",
			"Live request_otp call via the real public URL returned the expected generic response",
		)
	return _check(
		"http_self_test",
		"FAIL",
		"INTEGRATION",
		f"Expected HTTP 200 with the generic message, got HTTP {resp.status_code}, message={message!r}",
	)


def _check_reverse_proxy_trust(gateway_configured: bool):
	if not gateway_configured:
		return _check(
			"reverse_proxy_trust", "NOT_RUN", "INTEGRATION", "Skipped -- WhatsApp is not enabled/configured"
		)

	import requests

	url = frappe.utils.get_url("/api/method/otp_login.setup.request_ip_probe")
	seen = {}
	for label, spoof in (("A", _SPOOF_IP_A), ("B", _SPOOF_IP_B)):
		try:
			resp = requests.get(url, headers={"X-Forwarded-For": spoof}, timeout=15)
			seen[label] = resp.json().get("message", {}).get("request_ip")
		except Exception as e:
			return _check("reverse_proxy_trust", "BLOCKED", "INTEGRATION", f"Probe request failed: {e}")

	# This check calls the site's real PUBLIC url -- the same vantage point
	# any external caller has. It can only prove the untrusted-rejection half
	# of the trust boundary (a spoofed header from the public path must NOT
	# be honored); it cannot prove the positive "a real trusted hop IS
	# honored" half, since proving that requires running this probe from
	# inside the actual trusted reverse-proxy hop, not from the public
	# internet path. Scope stated explicitly rather than overclaimed.
	if seen.get("A") == _SPOOF_IP_A or seen.get("B") == _SPOOF_IP_B:
		return _check(
			"reverse_proxy_trust",
			"FAIL",
			"INTEGRATION",
			f"This deployment honors a caller-supplied X-Forwarded-For from the public path "
			f"(saw {seen}) -- IP-based rate limiting is spoofable from the internet. Fix the "
			f"reverse proxy's trusted-hop configuration.",
		)
	if seen.get("A") == seen.get("B") and seen.get("A") is not None:
		return _check(
			"reverse_proxy_trust",
			"PASS",
			"INTEGRATION",
			f"Public-path X-Forwarded-For is correctly ignored (resolved IP stayed {seen['A']} "
			f"regardless of the spoofed header). NOTE: this only proves the untrusted-rejection "
			f"half of the trust boundary -- confirm separately, from inside the real reverse-proxy "
			f"hop, that genuine client IPs are still captured correctly there.",
		)
	return _check(
		"reverse_proxy_trust", "BLOCKED", "INTEGRATION", f"Inconclusive probe results: {seen}"
	)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def request_ip_probe():
	"""Diagnostic-only: reports what IP this request resolved to. Harmless to
	expose publicly -- it reflects back only the caller's own resolved
	address, the same property many public "what's my IP" services expose."""
	return {"request_ip": frappe.local.request_ip}


def run_diagnostics(light: bool = False, quiet: bool = False) -> dict:
	checks = [
		_check_doctypes_exist(),
		_check_app_registered(),
	]
	if not light:
		settings = frappe.get_cached_doc("WhatsApp OTP Settings")
		channels_check = _check_channels_configured(settings)
		whatsapp_configured = bool(settings.enable_whatsapp_otp and settings.gateway_url)
		checks += [
			channels_check,
			_check_redis(),
			_check_scheduler(),
			_check_http_self_test(whatsapp_configured),
			_check_reverse_proxy_trust(whatsapp_configured),
		]

	# Exit-code / summary rule: non-zero iff APP or INFRA contains a FAIL, or
	# INTEGRATION contains a FAIL while CONFIG is PASS (at least one channel
	# fully configured, so the integration failure is real). CONFIG's own
	# FAIL never counts -- an unconfigured channel on a fresh install is
	# expected, not a failure.
	config_pass = any(c["category"] == "CONFIG" and c["status"] == "PASS" for c in checks)
	ok = not any(
		(c["category"] in ("APP", "INFRA") and c["status"] == "FAIL")
		or (c["category"] == "INTEGRATION" and c["status"] == "FAIL" and config_pass)
		for c in checks
	)

	if not quiet:
		for c in checks:
			print(f"{c['status']:7} [{c['category']:11}] {c['name']}: {c['detail']}")
		print(f"\nOverall: {'OK' if ok else 'FAIL'}")

	return {"ok": ok, "checks": checks}


@frappe.whitelist()
def run_diagnostics_api():
	if "System Manager" not in frappe.get_roles():
		frappe.throw("Not permitted", frappe.PermissionError)
	return run_diagnostics(light=False, quiet=True)


def run_diagnostics_cli():
	"""`bench --site <site> execute otp_login.setup.run_diagnostics_cli` --
	same checks as run_diagnostics(), but exits non-zero on failure for use
	in install.sh and CI."""
	result = run_diagnostics(light=False, quiet=False)
	sys.exit(0 if result["ok"] else 1)


def before_uninstall():
	"""Verified live (not assumed) that `bench uninstall-app` on this Frappe
	version drops the WhatsApp OTP Log and WhatsApp OTP Settings tables
	unconditionally -- there is no core mechanism to make uninstall skip a
	doctype's own app's tables. Since that data is operational/audit history,
	not an installation artifact, export it to a JSON file in the site's
	private files before the tables are dropped, so an operator who later
	regrets uninstalling (or re-installs) isn't left with nothing.
	"""
	settings = frappe.get_single("WhatsApp OTP Settings").as_dict()
	# Never export the gateway-call parameters -- they often carry secrets
	# (e.g. an Authorization header value stored as a literal parameter row,
	# per the app's own documented pattern for provider auth).
	settings.pop("parameters", None)

	logs = frappe.get_all(
		"WhatsApp OTP Log",
		fields=["mobile_no", "action", "status", "channels_sent", "ip_address", "detail", "creation"],
		limit_page_length=0,
	)

	backup = {
		"exported_at": str(now_datetime()),
		"note": "otp_login uninstall backup -- settings.parameters deliberately excluded (may hold secrets)",
		"settings": settings,
		"logs": logs,
	}

	filename = f"otp_login_uninstall_backup_{now_datetime().strftime('%Y%m%d_%H%M%S')}.json"
	path = frappe.utils.get_site_path("private", "files", filename)
	with open(path, "w") as f:
		json.dump(backup, f, indent=2, default=str)

	print(f"\n[otp_login] Uninstalling. {len(logs)} log row(s) and the Settings row "
		f"(excluding gateway parameters) were exported to:\n  {path}\n")


def after_install():
	"""Runs once, right after `bench install-app otp_login`. Deliberately
	small, deterministic, and fast -- touches only the APP category (does
	the Settings singleton exist, is the app registered) and never Redis/
	scheduler/HTTP, since the site may not be fully up and serving requests
	yet at this point in the install."""
	# frappe.get_single() returns the JSON-declared defaults in memory for any
	# field never before saved to tabSingles. Only save here if nothing has
	# ever been persisted for this doctype yet -- checked directly against
	# the real tabSingles table, not inferred from field values -- so a
	# second accidental call (or a future hooks change that calls this twice)
	# can never overwrite something an operator already configured.
	if not frappe.db.exists("Singles", {"doctype": "WhatsApp OTP Settings"}):
		settings = frappe.get_single("WhatsApp OTP Settings")
		settings.save(ignore_permissions=True)
	else:
		settings = frappe.get_single("WhatsApp OTP Settings")

	run_diagnostics(light=True, quiet=False)

	if settings.enable_whatsapp_otp and not settings.gateway_url:
		print(
			"\n[otp_login] Installed. Next step: set 'Gateway URL' in WhatsApp OTP Settings "
			"before WhatsApp OTPs can send.\n"
		)
