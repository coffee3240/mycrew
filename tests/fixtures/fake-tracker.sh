#!/usr/bin/env bash
set -euo pipefail
case "$1" in
  fetch) printf '# Add numbers\n\n- Tracker: fake #%s\n\n## Description\n\nadd(a, b) should return a + b\n' "$2" ;;
  comment|link-pr) echo "$1 $2 ${3:-}" >> "$HARNESS_DIR/tracker-calls.log" ;;
esac
