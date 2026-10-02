# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import hashlib
import json
import re
import secrets

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime

from otp_login.utils import find_user_by_mobile, normalize_mobile_no
from otp_login.whatsapp import send_whatsapp_otp

MOBILE_RE = re.compile(r"^\d{10}$")

# Always-on abuse ceiling, independent of WhatsApp OTP Settings -- protects
# a public, guest-callable endpoint even if the configurable limit below is
# accidentally (or deliberately) turned off. IP-based only, fixed window.
# Deliberately NOT a Settings field: its entire point is being a ceiling a
# misconfigured or compromised admin session can never weaken via the UI.
# Enforced structurally in _enforce_configurable_rate_limit() below via
# min(configured_limit, HARD_LIMIT_*) rather than just by convention -- do
# not "fix" this into a Settings field.
HARD_LIMIT_REQUEST_OTP = 100
HARD_LIMIT_VERIFY_OTP = 200
HARD_LIMIT_WINDOW_SECONDS = 60 * 60

# Internal action keys ("request_otp"/"verify_otp", used for cache-key naming)
# vs. the WhatsApp OTP Log doctype's Select field values -- keep distinct on
# purpose, mapped here rather than reused, so a typo in one doesn't silently
# corrupt the other.
ACTION_LABELS = {"request_otp": "Request OTP", "verify_otp": "Verify OTP"}


def _cache_key(normalized_mobile):
	return f"whatsapp_otp:{normalized_mobile}"


def _hash_otp(otp: str) -> str:
	return hashlib.sha256(otp.encode()).hexdigest()


def _get_settings():
	return frappe.get_cached_doc("WhatsApp OTP Settings")


def _bump_and_check(cache_key: str, limit: int, seconds: int) -> int:
	"""Atomic counter: INCR (creates at 0 then increments), only the request
	that actually created the key sets its TTL. Returns the new value."""
	value = frappe.cache.incrby(cache_key, 1)
	if value == 1:
		frappe.cache.expire(cache_key, seconds)
	return value


def _enforce_hard_safety_limit(action: str, normalized_mobile: str = ""):
	limit = HARD_LIMIT_REQUEST_OTP if action == "request_otp" else HARD_LIMIT_VERIFY_OTP
	cache_key = frappe.cache.make_key(f"otp_hardlimit:{action}:{frappe.local.request_ip}")
	if _bump_and_check(cache_key, limit, HARD_LIMIT_WINDOW_SECONDS) > limit:
		_log_event(
			normalized_mobile,
			ACTION_LABELS[action],
			"Rate Limited",
			detail="hard safety ceiling",
			rate_limit_basis="IP Address",
			rate_limit_limit=limit,
			rate_limit_window_seconds=HARD_LIMIT_WINDOW_SECONDS,
		)
		frappe.throw(_("Too many requests. Please try again later."), frappe.RateLimitExceededError)


def _enforce_configurable_rate_limit(action: str, normalized_mobile: str, settings) -> dict:
	"""Returns the effective {basis, limit, window} for logging, whether or not
	a limit was actually applied (empty dict if rate limiting is disabled)."""
	if not settings.enable_rate_limit:
		return {}

	hard_limit = HARD_LIMIT_REQUEST_OTP if action == "request_otp" else HARD_LIMIT_VERIFY_OTP
	if action == "request_otp":
		limit, seconds = cint(settings.request_otp_limit), cint(settings.request_otp_window_seconds)
	else:
		limit, seconds = cint(settings.verify_otp_limit), cint(settings.verify_otp_window_seconds)
	# Configuration can only ever tighten the hard safety ceiling, never loosen
	# it -- expressed structurally here, not just left to the hard-limit check
	# that also independently runs beforehand.
	limit = min(limit, hard_limit)

	use_mobile_basis = settings.rate_limit_basis == "Mobile Number" and bool(normalized_mobile)
	identity = normalized_mobile if use_mobile_basis else frappe.local.request_ip
	basis = "Mobile Number" if use_mobile_basis else "IP Address"

	cache_key = frappe.cache.make_key(f"otp_rl:{action}:{identity}")
	meta = {"rate_limit_basis": basis, "rate_limit_limit": limit, "rate_limit_window_seconds": seconds}

	if _bump_and_check(cache_key, limit, seconds) > limit:
		_log_event(normalized_mobile, ACTION_LABELS[action], "Rate Limited", **meta)
		frappe.throw(
			_("You hit the rate limit because of too many requests. Please try after sometime."),
			frappe.RateLimitExceededError,
		)

	return meta


def _log_event(
	mobile_no,
	action,
	status,
	detail=None,
	rate_limit_basis=None,
	rate_limit_limit=None,
	rate_limit_window_seconds=None,
):
	frappe.enqueue(
		method="otp_login.otp_log.log_otp_event",
		queue="short",
		mobile_no=mobile_no,
		action=action,
		status=status,
		ip_address=frappe.local.request_ip,
		detail=detail,
		rate_limit_basis=rate_limit_basis,
		rate_limit_limit=rate_limit_limit,
		rate_limit_window_seconds=rate_limit_window_seconds,
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def request_otp(mobile_no: str):
	normalized = normalize_mobile_no(mobile_no)

	_enforce_hard_safety_limit("request_otp", normalized)
	settings = _get_settings()

	if not MOBILE_RE.match(normalized):
		_log_event(normalized, "Request OTP", "Invalid Format")
		return {"message": _("If this number is registered, an OTP has been sent.")}

	rl_meta = _enforce_configurable_rate_limit("request_otp", normalized, settings)

	key = _cache_key(normalized)
	existing_raw = frappe.cache().get_value(key)
	if existing_raw:
		existing = json.loads(existing_raw)
		if now_datetime() < frappe.utils.get_datetime(existing["resend_after"]):
			_log_event(normalized, "Request OTP", "Resend Cooldown", **rl_meta)
			frappe.throw(_("Please wait before requesting another OTP."))

	rows = find_user_by_mobile(normalized, settings.user_identifier_field)
	if rows:
		user = rows[0][0]
		otp_length = cint(settings.otp_length)
		otp = f"{secrets.randbelow(10**otp_length):0{otp_length}d}"

		if frappe.conf.get("developer_mode"):
			frappe.logger().debug(f"[otp_login] OTP for {normalized}: {otp}")

		session = {
			"otp_hash": _hash_otp(otp),
			"attempts": 0,
			"user": user,
			"resend_after": str(add_to_date(now_datetime(), seconds=cint(settings.resend_cooldown_seconds))),
		}
		frappe.cache().set_value(key, json.dumps(session), expires_in_sec=cint(settings.otp_ttl_seconds))
		# WhatsApp gateway expects the number with country code, no "+" (e.g. 919582245232)
		send_whatsapp_otp(f"{settings.country_code}{normalized}", otp)
		_log_event(normalized, "Request OTP", "Sent", **rl_meta)
	else:
		_log_event(normalized, "Request OTP", "Not Registered", **rl_meta)

	# Same response either way -- don't reveal whether the number is registered
	return {"message": _("If this number is registered, an OTP has been sent.")}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def verify_otp(mobile_no: str, otp: str):
	normalized = normalize_mobile_no(mobile_no)

	_enforce_hard_safety_limit("verify_otp", normalized)
	settings = _get_settings()

	if not MOBILE_RE.match(normalized):
		_log_event(normalized, "Verify OTP", "Invalid Format")
		frappe.throw(_("Invalid or expired OTP"), frappe.AuthenticationError)

	rl_meta = _enforce_configurable_rate_limit("verify_otp", normalized, settings)

	key = _cache_key(normalized)
	raw = frappe.cache().get_value(key)
	if not raw:
		_log_event(normalized, "Verify OTP", "Invalid OTP", **rl_meta)
		frappe.throw(_("Invalid or expired OTP"), frappe.AuthenticationError)

	session = json.loads(raw)
	if cint(session["attempts"]) >= cint(settings.max_verify_attempts):
		frappe.cache().delete_value(key)
		_log_event(normalized, "Verify OTP", "Too Many Attempts", **rl_meta)
		frappe.throw(_("Too many attempts. Please request a new OTP."))

	if not secrets.compare_digest(session["otp_hash"], _hash_otp(otp)):
		session["attempts"] = cint(session["attempts"]) + 1
		frappe.cache().set_value(key, json.dumps(session), expires_in_sec=cint(settings.otp_ttl_seconds))
		_log_event(normalized, "Verify OTP", "Invalid OTP", **rl_meta)
		frappe.throw(_("Invalid or expired OTP"), frappe.AuthenticationError)

	frappe.cache().delete_value(key)
	frappe.local.login_manager.login_as(session["user"])
	_log_event(normalized, "Verify OTP", "Verified", **rl_meta)
	return {"message": _("Logged in successfully")}
