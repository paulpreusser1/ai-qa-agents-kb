#!/usr/bin/env bash
# sync.sh <run_id> - run once at the start of every workflow run.
#
#   * refuses without a run_id
#   * prints KB_ABSENT and exits 0 if the KB is not where it should be, so a
#     workflow can carry on without one
#   * refuses (exit 1) when `git config user.email` is empty: `author` on every
#     row and the run_id both derive from it, and a run recorded under an empty
#     author can never be attributed or counted
#   * pulls (rebase) when a remote exists, regenerates index/, and writes
#     .current-run so the hooks can stamp rows with the run_id
#   * prints `KB_OK <n active facts>`

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KB_BASENAME="ai-qa-agents-kb"

if [ "$#" -lt 1 ] || [ -z "${1:-}" ]; then
  echo "usage: bash bin/sync.sh <run_id>    (e.g. PROJ-123-20260103-jdoe)" >&2
  exit 1
fi
RUN_ID="$1"

TOP="$(git -C "$SCRIPT_DIR" rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$TOP" ] || [ "$(basename "$TOP")" != "$KB_BASENAME" ]; then
  echo "KB_ABSENT"
  exit 0
fi
cd "$TOP"

if [ -z "$(git config user.email 2>/dev/null || true)" ]; then
  echo "sync: git config user.email is empty; set it before running (author and run_id derive from it)" >&2
  exit 1
fi

if git remote get-url origin >/dev/null 2>&1; then
  # prompts and editor askpass off, token helper on when KB_GIT_TOKEN is set
  # (see bin/git-remote-env.sh) - a missing credential must not hang the run
  # shellcheck source=bin/git-remote-env.sh
  . "$TOP/bin/git-remote-env.sh"
  git "${KB_GIT_REMOTE_OPTS[@]}" pull --rebase --quiet origin main 2>/dev/null || \
    echo "sync: pull failed (auth: $KB_GIT_AUTH), continuing with the local KB" >&2
fi

if ! python3 "$TOP/bin/reindex.py" --quiet; then
  echo "sync: reindex failed" >&2
  echo "KB_ABSENT"
  exit 0
fi

printf '%s\n' "$RUN_ID" > "$TOP/.current-run"

N="$(python3 - "$TOP" <<'PY'
import os, sys
sys.path.insert(0, os.path.join(sys.argv[1], "bin"))
import kblib
root = sys.argv[1]
facts, _ = kblib.load_facts(root)
rows, _ = kblib.read_jsonl(os.path.join(root, "lifecycle.jsonl"))
folded = kblib.fold_lifecycle(rows, facts)
print(sum(1 for f in facts if kblib.state_of(f.id, folded) != "archived"))
PY
)"

echo "KB_OK $N"
