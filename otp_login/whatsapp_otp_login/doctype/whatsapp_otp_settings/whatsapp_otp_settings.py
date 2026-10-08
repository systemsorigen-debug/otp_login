# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import re

import frappe
from frappe.model.document import Document
from frappe.utils import cint

COUNTRY_CODE_RE = re.compile(r"^\d{1,4}$")


class WhatsAppOTPSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from otp_login.whatsapp_otp_login.doctype.whatsapp_otp_parameter.whatsapp_otp_parameter import (
			WhatsAppOTPParameter,
		)

		country_code: DF.Data
		email_account: DF.Link
		email_message: DF.TextEditor
		email_sender_name: DF.Data
		email_subject: DF.Data
		enable_email_otp: DF.Check
		enable_rate_limit: DF.Check
		enable_whatsapp_otp: DF.Check
		gateway_url: DF.SmallText
		log_retention_days: DF.Int
		max_verify_attempts: DF.Int
		otp_length: DF.Int
		otp_ttl_seconds: DF.Int
		parameters: DF.Table[WhatsAppOTPParameter]
		rate_limit_basis: DF.Literal["IP Address", "Mobile Number"]
		request_otp_limit: DF.Int
		request_otp_window_seconds: DF.Int
		resend_cooldown_seconds: DF.Int
		use_json: DF.Check
		use_post: DF.Check
		user_identifier_field: DF.Literal["mobile_no", "phone"]
		verify_otp_limit: DF.Int
		verify_otp_window_seconds: DF.Int
	# end: auto-generated types

	def validate(self):
		if not self.enable_whatsapp_otp and not self.enable_email_otp:
			frappe.throw("Enable at least one of WhatsApp OTP or Email OTP -- otherwise an OTP can never be delivered.")

		if self.enable_rate_limit:
			for field in (
				"request_otp_limit",
				"verify_otp_limit",
				"request_otp_window_seconds",
				"verify_otp_window_seconds",
			):
				if cint(self.get(field)) < 1:
					frappe.throw(f"{self.meta.get_label(field)} must be greater than 0")

		if cint(self.log_retention_days) < 1:
			frappe.throw("Log Retention Days must be greater than 0")

		if cint(self.otp_length) < 4 or cint(self.otp_length) > 10:
			frappe.throw("OTP Length must be between 4 and 10")

		for field in ("otp_ttl_seconds", "resend_cooldown_seconds", "max_verify_attempts"):
			if cint(self.get(field)) < 1:
				frappe.throw(f"{self.meta.get_label(field)} must be greater than 0")

		if self.enable_whatsapp_otp and not COUNTRY_CODE_RE.match(self.country_code or ""):
			frappe.throw("Country Code must be 1-4 digits, no '+' or spaces")
