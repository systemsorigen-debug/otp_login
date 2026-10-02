#!/usr/bin/env bash
# otp_login installer.
#
# Usage: bash install.sh <site-name> [options]
#
# Run from inside the bench directory (the one containing sites/, apps/).
# This is not a curl-pipe-to-bash one-liner on purpose: it authenticates to a
# private repo and mutates a real bench, so an operator should be able to
# read it first (git clone the repo, or download this file, then run it).
#
# Options:
#   --yes                                  Skip the confirmation prompt.
#                                           Never skips the forced-override
#                                           warning banner below.
#   --skip-get-app                         Resume after a multi-container
#                                           checklist has been applied --
#                                           runs install-app/migrate/verify
#                                           only, does not re-clone.
#   --force-single-container
#   --force-multi-container                Override topology detection when
#                                           it can't confidently classify
#                                           this environment. REQUIRES the
#                                           companion flag below -- neither
#                                           alone is sufficient.
#   --i-understand-this-may-corrupt-the-install
#                                           Required alongside either force
#                                           flag. Using it always prints a
#                                           warning banner, even with --yes.
#
# Env vars:
#   GITHUB_TOKEN   Optional. If set, used to authenticate the clone via a
#                  git http.extraHeader (never embedded in the URL) --
#                  for CI/unattended use. Humans should instead do a one-time
#                  authenticated clone via their platform's credential
#                  manager; see INSTALL.md.

set -euo pipefail

SUPPORTED_BRANCH="version-16"
APP_NAME="otp_login"
REPO_URL="https://github.com/systemsorigen-debug/otp_login.git"

SITE=""
YES=false
SKIP_GET_APP=false
FORCE_TOPOLOGY=""
ACK_DANGER=false

for arg in "$@"; do
	case "$arg" in
	--yes) YES=true ;;
	--skip-get-app) SKIP_GET_APP=true ;;
	--force-single-container) FORCE_TOPOLOGY="single" ;;
	--force-multi-container) FORCE_TOPOLOGY="multi" ;;
	--i-understand-this-may-corrupt-the-install) ACK_DANGER=true ;;
	-*)
		echo "Unknown option: $arg" >&2
		exit 2
		;;
	*) SITE="$arg" ;;
	esac
done

if [ -z "$SITE" ]; then
	echo "Usage: bash install.sh <site-name> [options]" >&2
	exit 2
fi

if [ -n "$FORCE_TOPOLOGY" ] && ! $ACK_DANGER; then
	echo "ERROR: --force-single-container/--force-multi-container requires" >&2
	echo "       --i-understand-this-may-corrupt-the-install as well." >&2
	echo "       Neither flag alone overrides topology detection." >&2
	exit 2
fi

BENCH_DIR="$(pwd)"
if [ ! -d "$BENCH_DIR/sites" ] || [ ! -d "$BENCH_DIR/apps" ]; then
	echo "ERROR: run this from inside a bench directory (expected sites/ and apps/ here)." >&2
	exit 2
fi

APP_DIR="$BENCH_DIR/apps/$APP_NAME"

# ---------------------------------------------------------------------------
# Phase 0a: Docker topology detection -- closed, enumerated, fails closed.
# ---------------------------------------------------------------------------
IS_DOCKER=false
[ -f /.dockerenv ] && IS_DOCKER=true

TOPOLOGY="not-docker"
if $IS_DOCKER; then
	PROC_HITS=0
	pgrep -f "gunicorn" >/dev/null 2>&1 && PROC_HITS=$((PROC_HITS + 1))
	pgrep -f "bench worker" >/dev/null 2>&1 && PROC_HITS=$((PROC_HITS + 1))
	pgrep -f "bench schedule" >/dev/null 2>&1 && PROC_HITS=$((PROC_HITS + 1))
	pgrep -f "node.*socketio" >/dev/null 2>&1 && PROC_HITS=$((PROC_HITS + 1))

	# "Confident" means the signature matches one of exactly two topologies
	# this project has already documented and observed on real
	# infrastructure (crm-vedicascholars/vedica3's single-container pattern,
	# and frappe_docker's main-stack multi-container pattern) -- not any
	# process count that merely looks plausible.
	if [ "$PROC_HITS" -eq 4 ]; then
		TOPOLOGY="single-container"
	elif [ "$PROC_HITS" -eq 1 ]; then
		TOPOLOGY="multi-container"
	else
		TOPOLOGY="unrecognized"
	fi
fi

if [ "$TOPOLOGY" = "unrecognized" ]; then
	echo "=========================================================================="
	echo "DOCKER TOPOLOGY COULD NOT BE CONFIDENTLY DETERMINED"
	echo "=========================================================================="
	echo "Saw $PROC_HITS of 4 expected process types (gunicorn, bench worker,"
	echo "bench schedule, socketio) in this container -- that doesn't match either"
	echo "topology this installer recognizes (all 4 together = single-container,"
	echo "exactly 1 = multi-container)."
	echo
	if [ -n "$FORCE_TOPOLOGY" ]; then
		echo "WARNING: automatic detection failed. You are overriding it with"
		echo "         --force-$([ "$FORCE_TOPOLOGY" = "single" ] && echo single || echo multi)-container."
		echo "         This installer is about to mutate the bench on that basis."
		echo "         Proceeding in 5 seconds... (Ctrl-C to abort)"
		sleep 5
		TOPOLOGY="${FORCE_TOPOLOGY}-container"
	else
		echo "Re-run with --force-single-container or --force-multi-container"
		echo "plus --i-understand-this-may-corrupt-the-install if you are certain"
		echo "which this environment actually is."
		exit 1
	fi
elif [ -n "$FORCE_TOPOLOGY" ]; then
	# Forced even though detection WAS confident -- still warn loudly, every time.
	echo "=========================================================================="
	echo "WARNING: topology override requested (--force-$FORCE_TOPOLOGY-container)"
	echo "         even though detection confidently found: $TOPOLOGY"
	echo "         Proceeding with the forced value in 5 seconds... (Ctrl-C to abort)"
	echo "=========================================================================="
	sleep 5
	TOPOLOGY="${FORCE_TOPOLOGY}-container"
fi

# ---------------------------------------------------------------------------
# Phase 0b: Installer state classification.
# ---------------------------------------------------------------------------
SITE_APPS_TXT="$BENCH_DIR/sites/$SITE/apps.txt"
APP_INSTALLED=false
if [ -f "$SITE_APPS_TXT" ] && grep -qx "$APP_NAME" "$SITE_APPS_TXT"; then
	APP_INSTALLED=true
fi

STATE=""
STATE_DETAIL=""
if $APP_INSTALLED && [ ! -d "$APP_DIR" ]; then
	STATE="BROKEN"
	STATE_DETAIL="Site lists $APP_NAME as installed, but $APP_DIR is missing."
elif $APP_INSTALLED; then
	STATE="INSTALLED"
	STATE_DETAIL="$APP_NAME is already installed on $SITE -- will run migrate only."
elif [ -d "$APP_DIR" ]; then
	STATE="PRESENT_BUT_UNREGISTERED"
	if [ -d "$APP_DIR/.git" ]; then
		REMOTE="$(git -C "$APP_DIR" remote get-url origin 2>/dev/null || echo "")"
		REF="$(git -C "$APP_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")"
		DIRTY="$(git -C "$APP_DIR" status --porcelain 2>/dev/null)"
		if [ "$REMOTE" = "$REPO_URL" ] && [ "$REF" = "$SUPPORTED_BRANCH" ] && [ -z "$DIRTY" ]; then
			STATE_DETAIL="Existing checkout matches (remote, branch, clean tree) -- will install-app against it, no re-clone."
		else
			STATE="BROKEN"
			STATE_DETAIL="$APP_DIR exists but doesn't match: remote=$REMOTE ref=$REF dirty=$([ -n "$DIRTY" ] && echo yes || echo no). Refusing to overwrite or reuse -- resolve by hand."
		fi
	else
		STATE="BROKEN"
		STATE_DETAIL="$APP_DIR exists and is not a git repository at all. Refusing to overwrite or reuse -- resolve by hand."
	fi
else
	STATE="ABSENT"
	STATE_DETAIL="Neither the app directory nor the site's install record exist -- normal fresh install."
fi

echo "=========================================================================="
echo "PREFLIGHT REPORT"
echo "=========================================================================="
echo "Site:            $SITE"
echo "Bench:           $BENCH_DIR"
echo "Docker:          $IS_DOCKER"
echo "Topology:        $TOPOLOGY"
echo "State:           $STATE"
echo "Detail:          $STATE_DETAIL"
echo "=========================================================================="

if [ "$STATE" = "BROKEN" ]; then
	echo "STOPPING: this state is never auto-repaired. Diagnose by hand." >&2
	exit 1
fi

if ! $YES; then
	read -r -p "Proceed? [y/N] " REPLY
	[ "$REPLY" = "y" ] || [ "$REPLY" = "Y" ] || exit 1
fi

# ---------------------------------------------------------------------------
# Phase 1: Install -- gated on state AND topology.
# ---------------------------------------------------------------------------
if [ "$TOPOLOGY" = "multi-container" ] && [ "$STATE" != "INSTALLED" ] && ! $SKIP_GET_APP; then
	cat <<'EOF'
==========================================================================
MULTI-CONTAINER DOCKER DETECTED -- MANUAL STEPS REQUIRED, NOTHING INSTALLED
==========================================================================
Nothing has been installed in any container. Before this can be installed,
apply these to docker-compose.yml and restart the stack:

1. Bind-mount the app source into EVERY service that touches this bench
   (backend, queue-short, queue-long, scheduler, websocket, AND the
   one-shot init/"configurator" service -- do not skip configurator, it
   silently regenerates apps.txt and will de-register this app on its
   next run if it lacks this mount):

     volumes:
       - ./volumes/apps/otp_login:/home/frappe/frappe-bench/apps/otp_login

2. Add PYTHONPATH to worker/scheduler/websocket services' environment:

     environment:
       PYTHONPATH: /home/frappe/frappe-bench/apps/otp_login

3. Fix bind-mount ownership before first use:

     chown -R 1000:1000 ./volumes/apps/otp_login

4. After recreating backend/websocket, restart the frontend/nginx service
   too (stale upstream IP resolution otherwise causes 502s):

     docker compose restart frontend

5. docker compose up -d   (recreate the affected services)

Then re-run:  bash install.sh <site-name> --yes --skip-get-app
to install + migrate + verify once the compose changes are live.
==========================================================================
EOF
	exit 0
fi

run_get_app() {
	if [ -n "${GITHUB_TOKEN:-}" ]; then
		set +x
		git -c "http.extraHeader=AUTHORIZATION: bearer ${GITHUB_TOKEN}" \
			-C "$BENCH_DIR" clone --branch "$SUPPORTED_BRANCH" "$REPO_URL" "$APP_DIR" --quiet
	else
		bench get-app "$APP_NAME" "$REPO_URL" --branch "$SUPPORTED_BRANCH"
	fi
}

case "$STATE" in
ABSENT)
	run_get_app
	bench --site "$SITE" install-app "$APP_NAME"
	bench --site "$SITE" migrate
	;;
PRESENT_BUT_UNREGISTERED)
	bench --site "$SITE" install-app "$APP_NAME"
	bench --site "$SITE" migrate
	;;
INSTALLED)
	bench --site "$SITE" migrate
	;;
esac

# ---------------------------------------------------------------------------
# Phase 3: Verify (Phase 2/Initialize already ran inside install-app's
# after_install hook for a fresh install; migrate-only paths re-run the
# full diagnostics here regardless).
# ---------------------------------------------------------------------------
echo "=========================================================================="
echo "RUNNING DIAGNOSTICS"
echo "=========================================================================="
set +e
bench --site "$SITE" execute otp_login.setup.run_diagnostics_cli
DIAG_EXIT=$?
set -e

echo
if [ "$DIAG_EXIT" -ne 0 ]; then
	echo "INSTALL COMPLETE WITH WARNINGS -- see diagnostics output above."
else
	echo "INSTALL OK."
fi
echo "Next step: set 'Gateway URL' (and country code / rate limits if needed)"
echo "in WhatsApp OTP Settings."

exit "$DIAG_EXIT"
