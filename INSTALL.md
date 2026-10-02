# Installing otp_login

## Requirements

- Frappe 16.18.2 (this repo's `version-16` branch).
- `git` available on the bench host.

## 0. One-time: private repo authentication

This repo is private. Set up authentication **once**, before running `install.sh` for the first
time on a given machine:

**Recommended — your platform's secure credential manager** (so the credential is never stored as
plain text on disk):
- Windows: Git Credential Manager (already the default with recent Git for Windows installs).
- Linux: whatever secure helper your distro provides (e.g. `libsecret` via
  `git config --global credential.helper libsecret`, after installing the `libsecret` git helper
  package).

Then, either way, do one manual authenticated clone so the credential gets stored — enter your
GitHub username and a Personal Access Token (not your password) at the prompt:

```bash
git clone https://github.com/systemsorigen-debug/otp_login.git /tmp/otp_login_authcheck
rm -rf /tmp/otp_login_authcheck
```

**Fallback, explicitly lower-security** — only if neither of the above is available on this
machine: `git config --global credential.helper store` persists the credential in a plain-text
file on disk. Use it only as a last resort, and be aware of what has access to that file.

For CI/unattended use, set a `GITHUB_TOKEN` environment variable instead — `install.sh` honors it
directly via a git `http.extraHeader`, never embedding it in a URL.

## 1. Install

From inside your bench directory:

```bash
bash install.sh <site-name>
```

What this does, and what it refuses to do automatically, is covered in full by the script's own
printed output — read that rather than this doc for the Docker multi-container checklist, so
there's only one place that checklist has to stay correct. In short:
- On a plain bench, or a Docker setup it can confidently identify as single-container, it installs
  the app, migrates, and runs diagnostics — one command.
- On a Docker setup it identifies as multi-container, it installs **nothing** and instead prints
  the exact `docker-compose.yml` changes needed; re-run with `--skip-get-app` once you've applied
  them and restarted the stack.
- On anything it can't confidently classify, it stops and asks you to confirm explicitly with
  `--force-single-container`/`--force-multi-container` plus
  `--i-understand-this-may-corrupt-the-install`.

## 2. First run

The installer's own diagnostics output tells you what's working and what still needs
configuring. A fresh install reports overall **OK** even with the gateway unconfigured — that's
expected. Open **WhatsApp OTP Settings** in the Desk and set at least **Gateway URL**.

## 3. If something goes wrong

Run diagnostics again at any time:

```bash
bench --site <site-name> execute otp_login.setup.run_diagnostics
```

or click **Run Diagnostics** on the WhatsApp OTP Settings form. Each check reports a category
(`APP`/`CONFIG`/`INFRA`/`INTEGRATION`) and status (`PASS`/`FAIL`/`BLOCKED`/`NOT_RUN`) — a `FAIL` on
`CONFIG` alone, or `NOT_RUN` on `INTEGRATION`, just means configuration is incomplete, not that
the app itself is broken.

## 4. Uninstall

`bench --site <site-name> remove-app otp_login` — **verify against this exact statement before
relying on it**: this repo's intent is that uninstalling preserves `WhatsApp OTP Log` history and
the `WhatsApp OTP Settings` row (operational/audit data, not installation artifacts) while
removing the app's schema/code registration. Confirm this is still true for the Frappe version in
use (see the Verification plan in the implementation record for how this was checked) before
assuming it unconditionally.

## Troubleshooting

- **`Module otp_login not found` / `SessionBootFailed` after a container restart (multi-container
  Docker only)**: the one-shot init/"configurator" container is missing the app's bind mount —
  see the checklist `install.sh` prints.
- **`ModuleNotFoundError: No module named 'otp_login'` in a worker/scheduler container**: that
  container's `PYTHONPATH` is missing the app directory — same checklist.
- **502s after a `backend`/`websocket` recreation**: restart `frontend`/nginx too.
