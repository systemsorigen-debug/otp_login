# otp_login

WhatsApp and/or Email OTP login for Frappe, additive to normal password login -- `/api/method/login`
is never touched. Adds two endpoints, `request_otp` and `verify_otp`, and logs a user in via Frappe
core's own passwordless-login primitive on success.

## Compatibility

Built and tested against **Frappe 16.18.2**, tracked on this repo's `version-16` branch (the same
convention this app's companion apps use for Frappe-version-scoped compatibility). Other 16.x
versions are untested, not guaranteed.

## What it does

One pair of endpoints, regardless of how many channels are enabled:

- `POST /api/method/otp_login.api.request_otp` (`identifier`) -- `identifier` may be a phone number
  **or** an email address; whichever one the caller enters, it's resolved to a single, real `User`
  first (phone against the configured `User Identifier Field`, email against `User.name` directly --
  a User's own name IS its email in Frappe). The OTP is then sent on **every channel that's both
  enabled in WhatsApp OTP Settings and actually populated on that resolved User** -- never on the raw
  value the caller typed. So a user who types their email still gets the code by WhatsApp too, if
  WhatsApp is enabled and their User record has a phone number (and symmetrically for someone who
  types their phone, if Email is enabled and they have an email -- which every User always does).
  Always returns the same generic response regardless of whether the identifier is registered, so the
  endpoint can't be used to enumerate users. (`mobile_no` is accepted as an alias for `identifier`, for
  callers written before email support existed.)
- `POST /api/method/otp_login.api.verify_otp` (`otp`, `identifier`) -- checks the code (constant-time
  comparison) and, on success, logs the user in exactly as a normal password login would (real session
  cookie, same mechanism Frappe uses for "login via email link"). One OTP value serves every channel it
  was sent on -- there's no per-channel code.
- Nothing is hardcoded: which channel(s) are enabled, the WhatsApp gateway URL/request shape/message
  template/country code, the email account/subject/message template, OTP length/validity/resend-
  cooldown/max-attempts, and which `User` field identifies someone by phone number are all set from
  **WhatsApp OTP Settings**, a System-Manager-only doctype. (The doctype keeps its original name for
  backward compatibility even though it now configures both channels.)

## Configuration

All in the Desk, under **WhatsApp OTP Settings**:

| Field | Meaning |
|---|---|
| Enable WhatsApp OTP / Enable Email OTP | Independent toggles -- enable one or both. At least one must be on (enforced on save); whichever are on, the same OTP fans out to each enabled channel the resolved User actually has a value for. |
| Gateway URL / Use POST / Use JSON Body / Parameters | *(WhatsApp)* The WhatsApp-sending HTTP call. `Parameters` rows support `{{otp}}`/`{{mobile_no}}` placeholders -- add any auth header your provider needs as a literal-value row. |
| Email Account / Sender Display Name / Email Subject / Email Message | *(Email)* Which outgoing Email Account to send from (blank = site default outgoing account), an optional display name, and a subject/message template -- both support `{{otp}}`. |
| Country Code | *(WhatsApp only)* Prefixed to the normalized 10-digit number before sending (e.g. `91` -> `919582245232`). Digits only, 1-4 digits, no `+`. |
| OTP Length / OTP Validity (seconds) / Resend Cooldown (seconds) / Max Verify Attempts | Channel-agnostic OTP generation and validation behavior -- applies the same regardless of which channel(s) deliver it. OTP length is 4-10 digits. Max attempts resets whenever a new OTP is issued. |
| User Identifier Field | Which `User` field (`mobile_no` or `phone`) identifies someone who enters a **phone number**. (Someone who enters an **email** is always matched against `User.name` directly, independent of this setting.) |
| Enable Rate Limiting / Rate Limit Basis / \*\_limit / \*\_window_seconds | A fully configurable layer on top of an always-on, non-configurable hard safety ceiling (see below). "Mobile Number" as a rate-limit basis now covers whatever the caller typed (phone or email) -- the option's name predates email support. |
| Log Retention Days | Auto-cleanup age for `WhatsApp OTP Log`, run daily. |

## The hard safety ceiling -- why one thing here is deliberately not configurable

Every public endpoint is also protected by a fixed, code-level rate ceiling (100 requests/hour,
200 verifications/hour, always IP-based) that the configurable layer above can only sit under,
never override -- enforced structurally as `min(configured_limit, HARD_LIMIT_*)` in
`api.py`, not just by convention. This is the one place in the app where "configurable" is
deliberately not the goal: it's a floor a misconfigured or compromised admin session can't weaken
via the UI. Don't move it into Settings.

## Install

See [INSTALL.md](INSTALL.md).

## License

MIT -- see [LICENSE](LICENSE).
