#!/bin/bash
# =============================================================================
#  billing_app — Safe Frappe v15 Install & Registration Script
#  Usage:
#    bash install_billing_app.sh [bench-dir] [site-name]
#    bash install_billing_app.sh <site-name>
#  Examples:
#    bash install_billing_app.sh ~/frappe-bench
#    bash install_billing_app.sh ~/frappe-bench waqastraders.skynodeservices.com
#    bash install_billing_app.sh waqastraders.skynodeservices.com
# =============================================================================

set -euo pipefail

ARG1="${1:-}"
ARG2="${2:-}"

if [ -n "$ARG1" ] && [ ! -d "$ARG1" ] && [[ "$ARG1" != */* ]]; then
  # Support passing <site-name> as the first argument from a bench directory
  if [ -f "$(pwd)/sites/apps.txt" ]; then
    BENCH_DIR="$(pwd)"
    SITE="$ARG1"
  elif [ -n "${HOME:-}" ] && [ -f "$HOME/frappe-bench/sites/apps.txt" ]; then
    BENCH_DIR="$HOME/frappe-bench"
    SITE="$ARG1"
  else
    BENCH_DIR="$ARG1"
    SITE="$ARG2"
  fi
else
  BENCH_DIR="${ARG1:-$HOME/frappe-bench}"
  if [ -z "$ARG1" ] && [ ! -f "$BENCH_DIR/sites/apps.txt" ] && [ -f "$(pwd)/sites/apps.txt" ]; then
    BENCH_DIR="$(pwd)"
  fi
  SITE="$ARG2"
fi

APPS_TXT="$BENCH_DIR/sites/apps.txt"
APP_DIR="$BENCH_DIR/apps/billing_app"

# ── Validate bench root & sites/apps.txt ──────────────────────────────────────
if [ ! -f "$APPS_TXT" ]; then
  echo "❌  sites/apps.txt not found at: $APPS_TXT" >&2
  echo "    Usage: bash install_billing_app.sh [bench-dir] [site-name]" >&2
  exit 1
fi

BENCH_DIR="$(cd "$BENCH_DIR" && pwd)"
APPS_TXT="$BENCH_DIR/sites/apps.txt"
APP_DIR="$BENCH_DIR/apps/billing_app"

echo ""
echo "════════════════════════════════════════"
echo "   billing_app Bench Registration"
echo "   Bench: $BENCH_DIR"
if [ -n "$SITE" ]; then
  echo "   Site:  $SITE"
fi
echo "════════════════════════════════════════"

# ── Step 1: Backup and register billing_app in sites/apps.txt ─────────────────
echo ""
echo "▶  Registering billing_app in sites/apps.txt..."
BACKUP_FILE="$BENCH_DIR/sites/apps.txt.bak.$(date +%F-%H%M)"
cp -- "$APPS_TXT" "$BACKUP_FILE"
echo "   ✔ Backup created: $BACKUP_FILE"

# Normalize CRLF -> LF, strip blank lines, and ensure trailing newline
sed -i -e 's/\r$//' -e '/^[[:space:]]*$/d' -e '$a\' "$APPS_TXT"

if grep -qx 'billing_app' "$APPS_TXT"; then
  echo "   ✔ billing_app is already registered in $APPS_TXT"
else
  echo 'billing_app' >> "$APPS_TXT"
  echo "   ✔ Added billing_app to $APPS_TXT"
fi

echo "   Current $APPS_TXT entries:"
sed 's/^/     - /' "$APPS_TXT"

# ── Step 2: Verify app directory & install Python package ─────────────────────
if [ ! -d "$APP_DIR" ]; then
  echo "❌  billing_app directory not found at: $APP_DIR" >&2
  echo "    Run: cd \"$BENCH_DIR\" && bench get-app --overwrite https://github.com/SkyNodeR730/billing_app.git" >&2
  exit 1
fi

if [ ! -x "$BENCH_DIR/env/bin/pip" ]; then
  echo "❌  Bench virtualenv pip not found at: $BENCH_DIR/env/bin/pip" >&2
  exit 1
fi

echo ""
echo "▶  Installing billing_app Python package..."
"$BENCH_DIR/env/bin/pip" install -e "$APP_DIR" -q
echo "   ✔ Done"

if ! command -v bench >/dev/null 2>&1; then
  echo "❌  'bench' command not found in PATH." >&2
  exit 1
fi

cd "$BENCH_DIR"

# ── Step 3: Site install/migrate/build/cache/restart (or build only) ──────────
if [ -n "$SITE" ]; then
  echo ""
  echo "▶  Checking installation status on site $SITE..."
  if bench --site "$SITE" list-apps 2>/dev/null | grep -qE '^billing_app([[:space:]]|$)'; then
    echo "   ✔ billing_app is already installed on $SITE"
  else
    echo "   Installing billing_app on site $SITE..."
    bench --site "$SITE" install-app billing_app
    echo "   ✔ Done"
  fi

  echo ""
  echo "▶  Running migrate on $SITE..."
  bench --site "$SITE" migrate
  echo "   ✔ Done"

  echo ""
  echo "▶  Building UI assets for billing_app..."
  bench build --app billing_app
  echo "   ✔ Done"

  echo ""
  echo "▶  Clearing cache on $SITE..."
  bench --site "$SITE" clear-cache
  echo "   ✔ Done"

  echo ""
  echo "▶  Restarting bench..."
  bench restart
  echo "   ✔ Done"

  echo ""
  echo "════════════════════════════════════════"
  echo "   ✅  billing_app installed successfully!"
  echo "   🌐  Login page: https://$SITE/billing_login"
  echo "════════════════════════════════════════"
  echo ""
else
  echo ""
  echo "▶  Building UI assets for billing_app..."
  bench build --app billing_app
  echo "   ✔ Done"

  echo ""
  echo "════════════════════════════════════════"
  echo "   ✅  billing_app registered & built!"
  echo "   Next, install on your site:"
  echo "     bench --site <site-name> install-app billing_app"
  echo "     bench --site <site-name> migrate"
  echo "     bench --site <site-name> clear-cache"
  echo "     bench restart"
  echo "════════════════════════════════════════"
  echo ""
fi
