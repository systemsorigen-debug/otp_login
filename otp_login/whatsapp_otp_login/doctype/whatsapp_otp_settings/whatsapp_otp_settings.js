// Copyright (c) 2026, Origen Systems and contributors
// For license information, please see license.txt

frappe.ui.form.on("WhatsApp OTP Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Run Diagnostics"), () => {
			frappe.call({
				method: "otp_login.setup.run_diagnostics_api",
				freeze: true,
				freeze_message: __("Running diagnostics..."),
				callback: (r) => {
					const result = r.message;
					if (!result) return;

					const rows = result.checks
						.map((c) => {
							const color =
								c.status === "PASS"
									? "green"
									: c.status === "FAIL"
									? "red"
									: c.status === "BLOCKED"
									? "orange"
									: "grey";
							return `<tr>
								<td>${frappe.utils.escape_html(c.category)}</td>
								<td>${frappe.utils.escape_html(c.name)}</td>
								<td><span style="color:${color}; font-weight:bold;">${frappe.utils.escape_html(c.status)}</span></td>
								<td>${frappe.utils.escape_html(c.detail)}</td>
							</tr>`;
						})
						.join("");

					frappe.msgprint({
						title: __("otp_login Diagnostics") + " — " + (result.ok ? __("OK") : __("FAIL")),
						indicator: result.ok ? "green" : "red",
						message: `<table class="table table-bordered">
							<thead><tr><th>${__("Category")}</th><th>${__("Check")}</th><th>${__("Status")}</th><th>${__("Detail")}</th></tr></thead>
							<tbody>${rows}</tbody>
						</table>
						<p class="text-muted">${__("CONFIG failures and INTEGRATION checks marked NOT_RUN are expected on a fresh, not-yet-configured install -- they don't count toward the overall result.")}</p>`,
					});
				},
			});
		});
	},
});
