# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, now_datetime


def log_otp_event(
	mobile_no,
	action,
	status,
	ip_address=None,
	channels_sent=None,
	detail=None,
	rate_limit_basis=None,
	rate_limit_limit=None,
	rate_limit_window_seconds=None,
):
	frappe.get_doc(
		{
			"doctype": "WhatsApp OTP Log",
			"mobile_no": mobile_no,
			"action": action,
			"status": status,
			"ip_address": ip_address,
			"channels_sent": channels_sent,
			"detail": detail,
			"rate_limit_basis": rate_limit_basis,
			"rate_limit_limit": rate_limit_limit,
			"rate_limit_window_seconds": rate_limit_window_seconds,
		}
	).insert(ignore_permissions=True)
	frappe.db.commit()


def delete_old_logs():
	settings = frappe.get_cached_doc("WhatsApp OTP Settings")
	days = settings.log_retention_days or 180
	cutoff = add_days(now_datetime(), -days)
	frappe.db.delete("WhatsApp OTP Log", {"creation": ["<", cutoff]})
	frappe.db.commit()
