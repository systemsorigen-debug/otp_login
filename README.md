# otp_login

WhatsApp-OTP login for Frappe, additive to normal password login — `/api/method/login` is never
touched. Adds two endpoints, `request_otp` and `verify_otp`, and logs a user in via Frappe core's
own passwordless-login primitive on success.

## Compatibility

Built and tested against **Frappe 16.18.2**, tracked on this repo's `version-16` branch (the same
convention this app's companion apps use for Frappe-version-scoped compatibility). Other 16.x
versions are untested, not guaranteed.

## What it does

- `POST /api/method/otp_login.api.request_otp` (`mobile_no`) — looks up an existing, enabled
  `User` by the configured identifier field, generates an OTP, stores a SHA-256 hash of it in
  Redis with a TTL, and sends it through a configurable HTTP gateway. Always returns the same
  generic response regardless of whether the number is registered, so the endpoint can't be used
  to enumerate users.
- `POST /api/method/otp_login.api.verify_otp` (`mobile_no`, `otp`) — checks the code
  (constant-time comparison) and, on success, logs the user in exactly as a normal password login
  would (real session cookie, same mechanism Frappe uses for "login via email link").
- Nothing is hardcoded: the gateway URL, request shape/message template, country code, OTP
  length/validity/resend-cooldown/max-attempts, and which `User` field identifies someone by phone
  number are all set from **WhatsApp OTP Settings**, a System-Manager-only doctype.

## Configuration

All in the Desk, under **WhatsApp OTP Settings**:

| Field | Meaning |
|---|---|
| Gateway URL / Use POST / Use JSON Body / Parameters | The WhatsApp-sending HTTP call. `Parameters` rows support `{{otp}}`/`{{mobile_no}}` placeholders — add any auth header your provider needs as a literal-value row. |
| Country Code | Prefixed to the normalized 10-digit number before sending (e.g. `91` → `919582245232`). Digits only, 1–4 digits, no `+`. |
| OTP Length / OTP Validity (seconds) / Resend Cooldown (seconds) / Max Verify Attempts | OTP generation and validation behavior. OTP length is 4–10 digits. Max attempts resets whenever a new OTP is issued for that number. |
| User Identifier Field | Which `User` field (`mobile_no` or `phone`) identifies someone by phone number. |
| Enable Rate Limiting / Rate Limit Basis / \*\_limit / \*\_window_seconds | A fully configurable layer on top of an always-on, non-configurable hard safety ceiling (see below). |
| Log Retention Days | Auto-cleanup age for `WhatsApp OTP Log`, run daily. |

## The hard safety ceiling — why one thing here is deliberately not configurable

Every public endpoint is also protected by a fixed, code-level rate ceiling (100 requests/hour,
200 verifications/hour, always IP-based) that the configurable layer above can only sit under,
never override — enforced structurally as `min(configured_limit, HARD_LIMIT_*)` in
`api.py`, not just by convention. This is the one place in the app where "configurable" is
deliberately not the goal: it's a floor a misconfigured or compromised admin session can't weaken
via the UI. Don't move it into Settings.

## Install

See [INSTALL.md](INSTALL.md).

## License

MIT — see [LICENSE](LICENSE).
