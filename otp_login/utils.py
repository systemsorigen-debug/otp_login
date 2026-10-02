# Copyright (c) 2026, Origen Systems and contributors
# For license information, please see license.txt

import re

import frappe


def normalize_mobile_no(raw: str) -> str:
	"""Return the last 10 digits of any input, stripping everything else."""
	digits = re.sub(r"\D", "", raw or "")
	return digits[-10:] if len(digits) >= 10 else digits


def find_user_by_mobile(normalized: str):
	"""Match against stored mobile_no regardless of separators/country code
	prefix, since we don't control how existing User records were entered."""
	if not normalized:
		return []
	return frappe.db.sql(
		"""
		select name from tabUser
		where enabled = 1
		  and right(
			replace(replace(replace(replace(mobile_no, ' ', ''), '-', ''), '(', ''), ')', ''),
			10
		  ) = %s
		limit 1
		""",
		(normalized,),
	)
