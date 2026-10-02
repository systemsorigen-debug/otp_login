# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import frappe


def execute():
	"""Backfill the new OTP-behaviour fields on the existing WhatsApp OTP
	Settings singleton to the values that matched today's hardcoded behavior
	before this upgrade, so an already-live install sees zero behavior change.

	Only ever sets a field that is still blank/falsy -- never an unconditional
	assignment, so a value an operator has already configured (between schema
	sync and this patch running, or on any later re-migrate) is left alone.
	"""
	settings = frappe.get_single("WhatsApp OTP Settings")
	defaults = {
		"country_code": "91",
		"otp_length": 6,
		"otp_ttl_seconds": 300,
		"resend_cooldown_seconds": 60,
		"max_verify_attempts": 5,
		"user_identifier_field": "mobile_no",
	}

	changed = False
	for field, value in defaults.items():
		if not settings.get(field):
			settings.set(field, value)
			changed = True

	if changed:
		settings.flags.ignore_permissions = True
		settings.save()
