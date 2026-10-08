# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import frappe

DEFAULT_SUBJECT = "Your OTP Code"
DEFAULT_MESSAGE = (
	"<p>Your OTP code is <strong>{{otp}}</strong>. It will expire shortly. "
	"If you did not request this, you can ignore this email.</p>"
)


def _mask_email(email: str) -> str:
	try:
		local, domain = email.split("@", 1)
		if len(local) <= 2:
			masked_local = "*" * len(local)
		else:
			masked_local = local[0] + "*" * (len(local) - 2) + local[-1]
		return masked_local + "@" + domain
	except Exception:
		return "***"


def _resolve_sender(settings) -> str | None:
	"""Returns a ready-to-use sender string ("Name <email>" or bare email),
	or None to let frappe.sendmail fall back to its own default outgoing
	account."""
	email_id = None
	if settings.email_account:
		email_id = frappe.db.get_value("Email Account", settings.email_account, "email_id")
	if not email_id:
		email_id = frappe.db.get_value(
			"Email Account", {"enable_outgoing": 1, "default_outgoing": 1}, "email_id"
		)
	if not email_id:
		return None
	if settings.email_sender_name:
		return f"{settings.email_sender_name} <{email_id}>"
	return email_id


def _send_email_otp_job(to_email_masked: str, to_email: str, sender, subject: str, message: str):
	"""Runs in the background queue. Never raises into the caller -- logs on
	failure. Never logs the OTP itself, same discipline as whatsapp.py."""
	try:
		frappe.sendmail(
			recipients=[to_email],
			sender=sender,
			subject=subject,
			message=message,
			now=True,
		)
	except Exception:
		frappe.log_error(
			title="Email OTP send failed",
			message=f"Failed to send OTP to {to_email_masked}",
		)


def send_email_otp(to_email: str, otp: str, settings):
	subject = frappe.render_template(settings.email_subject or DEFAULT_SUBJECT, {"otp": otp})
	message = frappe.render_template(settings.email_message or DEFAULT_MESSAGE, {"otp": otp})
	sender = _resolve_sender(settings)
	masked = _mask_email(to_email)

	frappe.enqueue(
		method=_send_email_otp_job,
		queue="short",
		timeout=300,
		to_email_masked=masked,
		to_email=to_email,
		sender=sender,
		subject=subject,
		message=message,
	)
