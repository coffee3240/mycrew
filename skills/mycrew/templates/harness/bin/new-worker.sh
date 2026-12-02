#!/usr/bin/env bash
# mycrew: run (see harness.py)
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"$here/doctor.sh" >/dev/null || { "$here/doctor.sh"; exit 1; }
exec python3 "$here/harness.py" run "$@"
