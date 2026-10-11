#!/bin/bash
# =============================================================================
#  billing_app — One-Shot Install Script
#  Usage: bash install_billing_app.sh <site-name>
#  Example: bash install_billing_app.sh waqastraders.skynodeservices.com
# =============================================================================

set -e

SITE=${1:-""}
BENCH_DIR="$(pwd)"
APP_DIR="$BENCH_DIR/apps/billing_app"

# ── Validate ──────────────────────────────────────────────────────────────────
if [ -z "$SITE" ]; then
  echo "❌  Please provide a site name."
  echo "    Usage: bash install_billing_app.sh <site-name>"
  exit 1
fi

if [ ! -d "$APP_DIR" ]; then
  echo "❌  billing_app not found in apps/ folder."
  echo "    Please copy the billing_app directory to: $APP_DIR"
  exit 1
fi

echo ""
echo "════════════════════════════════════════"
echo "   Installing billing_app → $SITE"
echo "════════════════════════════════════════"

# ── Step 1: Register app in Python environment ────────────────────────────────
echo ""
echo "▶  Step 1/5: Installing Python package..."
"$BENCH_DIR/env/bin/pip" install -e "$APP_DIR" -q
echo "   ✔ Done"

# ── Step 2: Register in sites/apps.txt ───────────────────────────────────────
echo ""
echo "▶  Step 2/5: Registering in sites/apps.txt..."
APPS_TXT="$BENCH_DIR/sites/apps.txt"

# Ensure last line has a newline before appending
if [ -s "$APPS_TXT" ] && [ "$(tail -c1 "$APPS_TXT" | wc -l)" -eq 0 ]; then
  echo "" >> "$APPS_TXT"
fi

if ! grep -qx "billing_app" "$APPS_TXT"; then
  echo "billing_app" >> "$APPS_TXT"
  echo "   ✔ Added billing_app to sites/apps.txt"
else
  echo "   ✔ Already registered in sites/apps.txt"
fi

# ── Step 3: Install on site ───────────────────────────────────────────────────
echo ""
echo "▶  Step 3/5: Installing app on site $SITE..."
bench --site "$SITE" install-app billing_app
echo "   ✔ Done"

# ── Step 4: Build Assets ──────────────────────────────────────────────────────
echo ""
echo "▶  Step 4/6: Building UI Assets..."
bench build --app billing_app
echo "   ✔ Done"

# ── Step 5: Migrate ───────────────────────────────────────────────────────────
echo ""
echo "▶  Step 5/6: Running migrate..."
bench --site "$SITE" migrate
echo "   ✔ Done"

# ── Step 6: Restart ───────────────────────────────────────────────────────────
echo ""
echo "▶  Step 6/6: Restarting bench..."
bench restart
echo "   ✔ Done"

echo ""
echo "════════════════════════════════════════"
echo "   ✅  billing_app installed successfully!"
echo "   🌐  Login page: https://$SITE/billing_login"
echo "════════════════════════════════════════"
echo ""
