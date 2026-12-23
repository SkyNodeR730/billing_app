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
echo "▶  Step 1/7: Installing Python package..."
"$BENCH_DIR/env/bin/pip" install -e "$APP_DIR" -q
echo "   ✔ Done"

# ── Step 2: Register in sites/apps.txt ───────────────────────────────────────
echo ""
echo "▶  Step 2/7: Registering in sites/apps.txt..."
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
echo "▶  Step 3/7: Installing app on site $SITE..."
bench --site "$SITE" install-app billing_app
echo "   ✔ Done"

# ── Step 4: Migrate ───────────────────────────────────────────────────────────
echo ""
echo "▶  Step 4/7: Running migrate..."
bench --site "$SITE" migrate
echo "   ✔ Done"

# ── Step 5: Build Assets ──────────────────────────────────────────────────────
echo ""
echo "▶  Step 5/7: Building UI Assets..."
bench build --app billing_app
echo "   ✔ Done"

# ── Step 6: Clear Cache ───────────────────────────────────────────────────────
echo ""
echo "▶  Step 6/7: Clearing site cache..."
bench --site "$SITE" clear-cache
echo "   ✔ Done"

# ── Step 7: Restart ───────────────────────────────────────────────────────────
echo ""
echo "▶  Step 7/7: Restarting bench..."
bench restart
echo "   ✔ Done"

echo ""
echo "════════════════════════════════════════"
echo "   ✅  billing_app installed successfully!"
echo "   🌐  Login page: https://$SITE/billing_login"
echo "════════════════════════════════════════"
echo ""
