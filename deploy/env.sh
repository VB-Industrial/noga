# Usage: cd ~/noga && source deploy/env.sh
noga_project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source "$noga_project_root/.venv/bin/activate"
export PYTHONPATH="$noga_project_root/.upstream/types"
unset noga_project_root
