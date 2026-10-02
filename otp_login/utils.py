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


def normalize_mobile_no(raw: str) -> str:
	"""Return the last 10 digits of any input, stripping everything else."""
	digits = re.sub(r"\D", "", raw or "")
	return digits[-10:] if len(digits) >= 10 else digits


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
