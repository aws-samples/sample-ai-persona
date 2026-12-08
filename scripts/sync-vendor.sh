#!/bin/bash
# Copy the browser libraries pinned in vendor/package.json into web/static/js/vendor.
# Usage: ./scripts/sync-vendor.sh
#
# To update a library: change its version in vendor/package.json, run
#   (cd vendor && npm install --package-lock-only --ignore-scripts)
# then run this script and commit the lockfile and the copied files together.
# dicebear.min.js is a custom bundle and is rebuilt by hand
# (web/static/js/vendor/dicebear.README.md).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
MANIFEST_DIR="$PROJECT_ROOT/vendor"
TARGET_DIR="$PROJECT_ROOT/web/static/js/vendor"

cd "$MANIFEST_DIR"
# --ignore-scripts: install hooks are never needed to copy prebuilt dist files
npm ci --ignore-scripts --no-audit --no-fund

# Copy byte for byte except the trailing pointer to the .map file, which is not shipped
TARGET_DIR="$TARGET_DIR" node -e '
const fs = require("fs");
const path = require("path");
const files = require("./package.json").vendorFiles;
for (const [target, source] of Object.entries(files)) {
  const text = fs.readFileSync(path.join("node_modules", source), "utf8");
  const body = text.replace(/\n?\/\/# sourceMappingURL=\S+\s*$/, "");
  fs.writeFileSync(path.join(process.env.TARGET_DIR, target), body);
  console.log(`Copied ${source} -> web/static/js/vendor/${target}`);
}
'
