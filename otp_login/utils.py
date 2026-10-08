# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import re

import frappe

# Closed allow-list of User fields otp_login is allowed to look identities up
# against. `identifier_field` is interpolated into the SQL column position
# below, so it must NEVER come from anywhere except this allow-list -- it is
# only ever set from WhatsApp OTP Settings.user_identifier_field, itself a
# Select field constrained to exactly these two options, never from request
# input. Do not widen this without also widening the doctype's Select options.
ALLOWED_USER_IDENTIFIER_FIELDS = {"mobile_no", "phone"}

MOBILE_RE = re.compile(r"^\d{10}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_mobile_no(raw: str) -> str:
	"""Return the last 10 digits of any input, stripping everything else."""
	digits = re.sub(r"\D", "", raw or "")
	return digits[-10:] if len(digits) >= 10 else digits


def classify_identifier(raw: str):
	"""Returns (kind, normalized) where kind is "mobile", "email", or "invalid".

	A caller may type either a phone number or an email into the same single
	input -- this is the one place that decides which. Presence of "@" is
	enough to route to the email branch; anything else is treated as a phone
	number candidate.
	"""
	raw = (raw or "").strip()
	if "@" in raw:
		candidate = raw.lower()
		if EMAIL_RE.match(candidate):
			return "email", candidate
		return "invalid", candidate
	normalized = normalize_mobile_no(raw)
	if MOBILE_RE.match(normalized):
		return "mobile", normalized
	return "invalid", normalized


def find_user_by_mobile(normalized: str, identifier_field: str = "mobile_no"):
	"""Match against the configured identifier field regardless of
	separators/country code prefix, since we don't control how existing User
	records were entered."""
	if identifier_field not in ALLOWED_USER_IDENTIFIER_FIELDS:
		frappe.throw(f"Unsupported user identifier field: {identifier_field}")
	if not normalized:
		return []
	return frappe.db.sql(
		f"""
		select name from tabUser
		where enabled = 1
		  and right(
			replace(replace(replace(replace({identifier_field}, ' ', ''), '-', ''), '(', ''), ')', ''),
			10
		  ) = %s
		limit 1
		""",
		(normalized,),
	)


def find_user_by_email(normalized_email: str):
	"""A User's own `name` IS its email address in Frappe -- matched
	case-insensitively since callers may type different casing than what was
	stored."""
	if not normalized_email:
		return None
	rows = frappe.db.sql(
		"select name from tabUser where enabled = 1 and lower(name) = %s limit 1",
		(normalized_email,),
	)
	return rows[0][0] if rows else None


def find_user_by_identifier(kind: str, normalized: str, settings):
	"""Resolve whatever the caller typed (already classified by
	classify_identifier) to a real, enabled User -- or None. Once resolved,
	the caller (api.py) looks at that User's own mobile_no/phone and email to
	decide which enabled channel(s) can actually reach them; it never sends
	to the raw typed value directly."""
	if kind == "mobile":
		rows = find_user_by_mobile(normalized, settings.user_identifier_field)
		return rows[0][0] if rows else None
	if kind == "email":
		return find_user_by_email(normalized)
	return None
