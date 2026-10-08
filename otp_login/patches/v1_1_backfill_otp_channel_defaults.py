# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import frappe


def execute():
	"""Backfill the new channel-toggle fields on the existing WhatsApp OTP
	Settings singleton. Before this upgrade there was only ever one channel
	(WhatsApp), so an existing install must come out of migrate with
	enable_whatsapp_otp=1 -- otherwise a site that already had a working
	gateway configured would silently stop sending OTPs the moment this
	upgrade's schema sync adds the new, unset field (a Check field with no
	stored row reads as falsy, not as its JSON default -- confirmed live on
	vedica3, where `frappe.get_cached_doc` read both new fields as missing
	right after migrate, matching the v1_0 patch's own documented reasoning
	for why this needs an explicit backfill rather than relying on the
	schema's declared default).

	Only ever sets a field that is still blank/falsy -- never unconditional --
	so a value an operator already configured between schema sync and this
	patch running is left alone, same rule as v1_0.
	"""
	settings = frappe.get_single("WhatsApp OTP Settings")

	changed = False
	if not settings.enable_whatsapp_otp:
		settings.set("enable_whatsapp_otp", 1)
		changed = True
	# enable_email_otp intentionally stays at its default (0/off) -- email is
	# a new capability, not something an existing install was ever relying on.

	if changed:
		settings.flags.ignore_permissions = True
		settings.save()
