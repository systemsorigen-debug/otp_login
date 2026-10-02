# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import frappe
from frappe.core.doctype.sms_settings.sms_settings import send_request


def _send_whatsapp_otp_job(mobile_no_masked: str, gateway_url: str, params: dict, use_post: bool, use_json: bool):
	"""Runs in the background queue. Never raises into the caller -- logs on failure."""
	try:
		send_request(gateway_url=gateway_url, params=params, use_post=use_post, use_json=use_json)
	except Exception:
		frappe.log_error(
			title="WhatsApp OTP send failed",
			message=f"Failed to send OTP to {mobile_no_masked}",  # never log the OTP itself
		)


def send_whatsapp_otp(mobile_no: str, otp: str):
	settings = frappe.get_single("WhatsApp OTP Settings")
	if not settings.gateway_url:
		frappe.throw("WhatsApp OTP Settings is not configured")

	params = {
		row.parameter: row.value.replace("{{otp}}", otp).replace("{{mobile_no}}", mobile_no)
		for row in settings.parameters
	}
	masked = mobile_no[:2] + "*" * max(len(mobile_no) - 4, 0) + mobile_no[-2:] if len(mobile_no) > 4 else "***"

	frappe.enqueue(
		method=_send_whatsapp_otp_job,
		queue="short",
		timeout=300,
		mobile_no_masked=masked,
		gateway_url=settings.gateway_url,
		params=params,
		use_post=bool(settings.use_post),
		use_json=bool(settings.use_json),
	)
