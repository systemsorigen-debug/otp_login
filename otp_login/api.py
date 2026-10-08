# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import hashlib
import json
import secrets

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime

from otp_login.email import send_email_otp
from otp_login.utils import classify_identifier, find_user_by_identifier
from otp_login.whatsapp import send_whatsapp_otp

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


def _cache_key(kind: str, normalized: str) -> str:
	return f"otp_login:{kind}:{normalized}"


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


def _enforce_hard_safety_limit(action: str, normalized: str = ""):
	limit = HARD_LIMIT_REQUEST_OTP if action == "request_otp" else HARD_LIMIT_VERIFY_OTP
	cache_key = frappe.cache.make_key(f"otp_hardlimit:{action}:{frappe.local.request_ip}")
	if _bump_and_check(cache_key, limit, HARD_LIMIT_WINDOW_SECONDS) > limit:
		_log_event(
			normalized,
			ACTION_LABELS[action],
			"Rate Limited",
			detail="hard safety ceiling",
			rate_limit_basis="IP Address",
			rate_limit_limit=limit,
			rate_limit_window_seconds=HARD_LIMIT_WINDOW_SECONDS,
		)
		frappe.throw(_("Too many requests. Please try again later."), frappe.RateLimitExceededError)


def _enforce_configurable_rate_limit(action: str, normalized: str, settings) -> dict:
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

	# "Mobile Number" is the option's stored label from before email support
	# existed; its behavior now covers whatever the caller actually typed
	# (phone or email) -- renaming the stored Select value would need a data
	# migration for no behavioral gain, so the label stays, the meaning widens.
	use_identity_basis = settings.rate_limit_basis == "Mobile Number" and bool(normalized)
	identity = normalized if use_identity_basis else frappe.local.request_ip
	basis = settings.rate_limit_basis if use_identity_basis else "IP Address"

	cache_key = frappe.cache.make_key(f"otp_rl:{action}:{identity}")
	meta = {"rate_limit_basis": basis, "rate_limit_limit": limit, "rate_limit_window_seconds": seconds}

	if _bump_and_check(cache_key, limit, seconds) > limit:
		_log_event(normalized, ACTION_LABELS[action], "Rate Limited", **meta)
		frappe.throw(
			_("You hit the rate limit because of too many requests. Please try after sometime."),
			frappe.RateLimitExceededError,
		)

	return meta


def _log_event(
	identifier,
	action,
	status,
	channels_sent=None,
	detail=None,
	rate_limit_basis=None,
	rate_limit_limit=None,
	rate_limit_window_seconds=None,
):
	frappe.enqueue(
		method="otp_login.otp_log.log_otp_event",
		queue="short",
		mobile_no=identifier,
		action=action,
		status=status,
		ip_address=frappe.local.request_ip,
		channels_sent=channels_sent,
		detail=detail,
		rate_limit_basis=rate_limit_basis,
		rate_limit_limit=rate_limit_limit,
		rate_limit_window_seconds=rate_limit_window_seconds,
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def request_otp(identifier: str = None, mobile_no: str = None, email: str = None):
	"""One endpoint for both channels. `identifier` may be a phone number or
	an email address -- `mobile_no`/`email` are kept as accepted aliases so
	existing callers that pass either name explicitly keep working unchanged
	(confirmed live: a real caller already sends `email=` against this
	endpoint, so this isn't a hypothetical alias). Resolves to a real User
	first, then sends the same OTP on every channel that's both enabled in
	Settings and actually populated on that User -- never on the raw value
	the caller typed, so a caller who logs in with their email still gets
	the code on WhatsApp too, if that's enabled and their User record has a
	mobile_no/phone set (and vice versa).
	"""
	raw = identifier or mobile_no or email
	kind, normalized = classify_identifier(raw)

	_enforce_hard_safety_limit("request_otp", normalized)
	settings = _get_settings()

	if kind == "invalid":
		_log_event(normalized, "Request OTP", "Invalid Format")
		return {"message": _("If this is registered, an OTP has been sent.")}

	rl_meta = _enforce_configurable_rate_limit("request_otp", normalized, settings)

	key = _cache_key(kind, normalized)
	existing_raw = frappe.cache().get_value(key)
	if existing_raw:
		existing = json.loads(existing_raw)
		if now_datetime() < frappe.utils.get_datetime(existing["resend_after"]):
			_log_event(normalized, "Request OTP", "Resend Cooldown", **rl_meta)
			frappe.throw(_("Please wait before requesting another OTP."))

	user = find_user_by_identifier(kind, normalized, settings)
	if user:
		# Always read the actual contact fields off the resolved User --
		# never reuse the caller's raw input as the send target, since it
		# may only be one of the two channels' identifiers.
		target_mobile = frappe.db.get_value("User", user, settings.user_identifier_field)
		target_email = user  # a User's `name` IS its email in Frappe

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

		channels = []
		if settings.enable_whatsapp_otp and target_mobile:
			# WhatsApp gateway expects the number with country code, no "+" (e.g. 919582245232)
			send_whatsapp_otp(f"{settings.country_code}{target_mobile}", otp)
			channels.append("WhatsApp")
		if settings.enable_email_otp and target_email:
			send_email_otp(target_email, otp, settings)
			channels.append("Email")

		if channels:
			_log_event(normalized, "Request OTP", "Sent", channels_sent=", ".join(channels), **rl_meta)
		else:
			_log_event(
				normalized,
				"Request OTP",
				"Not Registered",
				detail="matched a User, but no enabled channel had a value to send to",
				**rl_meta,
			)
	else:
		_log_event(normalized, "Request OTP", "Not Registered", **rl_meta)

	# Same response either way -- don't reveal whether the identifier is registered
	return {"message": _("If this is registered, an OTP has been sent.")}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def verify_otp(otp: str, identifier: str = None, mobile_no: str = None, email: str = None):
	raw = identifier or mobile_no or email
	kind, normalized = classify_identifier(raw)

	_enforce_hard_safety_limit("verify_otp", normalized)
	settings = _get_settings()

	if kind == "invalid":
		_log_event(normalized, "Verify OTP", "Invalid Format")
		frappe.throw(_("Invalid or expired OTP"), frappe.AuthenticationError)

	rl_meta = _enforce_configurable_rate_limit("verify_otp", normalized, settings)

	key = _cache_key(kind, normalized)
	raw_session = frappe.cache().get_value(key)
	if not raw_session:
		_log_event(normalized, "Verify OTP", "Invalid OTP", **rl_meta)
		frappe.throw(_("Invalid or expired OTP"), frappe.AuthenticationError)

	session = json.loads(raw_session)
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
