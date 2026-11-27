#!/usr/bin/env bash
# Local virtualenv only. Does not change CAN, services, firmware or OS packages.
set -euo pipefail
noga_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
noga_python="${NOGA_PYTHON:-python3}"
noga_extra=""
case "${1:-}" in
  "") ;;
  --can) noga_extra="[can]" ;;
  --dev) noga_extra="[can,dev]" ;;
  *) echo "Usage: bash deploy/install.sh [--can|--dev]" >&2; exit 2 ;;
esac
env -u PYTHONPATH "$noga_python" -c 'import sys; assert sys.version_info[:2] == (3,12), "Pinned deployment uses Python 3.12"'
env -u PYTHONPATH "$noga_python" -m venv "$noga_root/.venv"
env -u PYTHONPATH "$noga_root/.venv/bin/python" -m pip install -c "$noga_root/deploy/constraints-py312.txt" -e "$noga_root$noga_extra"
if [[ -n "$noga_extra" ]]; then
  env -u PYTHONPATH "$noga_root/.venv/bin/python" "$noga_root/tools/prepare_upstream.py"
fi
printf 'Installed locally. Run: source .venv/bin/activate\nFor CAN: export PYTHONPATH="%s/.upstream/types"\n' "$noga_root"
