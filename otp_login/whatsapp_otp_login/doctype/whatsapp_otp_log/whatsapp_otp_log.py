# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class WhatsAppOTPLog(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		action: DF.Literal["Request OTP", "Verify OTP"]
		detail: DF.SmallText | None
		ip_address: DF.Data | None
		mobile_no: DF.Data | None
		rate_limit_basis: DF.Literal["", "IP Address", "Mobile Number"]
		rate_limit_limit: DF.Int
		rate_limit_window_seconds: DF.Int
		status: DF.Literal[
			"Sent",
			"Not Registered",
			"Invalid Format",
			"Rate Limited",
			"Resend Cooldown",
			"Verified",
			"Invalid OTP",
			"Too Many Attempts",
		]
	# end: auto-generated types

	pass
