#!/usr/bin/env bash
# mycrew: review (see harness.py)
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/harness.py" review "$@"
