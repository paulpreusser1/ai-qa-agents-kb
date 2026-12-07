#!/usr/bin/env bash
# publish.sh - the only sanctioned way to commit facts and rows into the KB.
#
# Contract: SCHEMA.md §4 publish.sh contract.
#   preconditions  toplevel basename == ai-qa-agents-kb; branch == main;
#                  git config user.email non-empty (author and the commit
#                  identity derive from it)
#   stage rules    A (or untracked) under facts/            -> ok
#                  A (or untracked) stats/<author>.jsonl     -> ok (an author's
#                     first run creates the file; nothing
#                     else new outside facts/ is)
#                  M under facts/ where ONLY the `skills:` list
#                     and/or the `verify:` command changed, and
#                     lifecycle.jsonl gained a matching
#                     {"event":"refile"} / {"event":"reverify"}
#                     row per changed key
#                     (bin/refile-check.py)                  -> ok
#                  M on ledger.jsonl / lifecycle.jsonl /
#                     stats/*.jsonl, byte-prefix append only -> ok
#                  anything else                             -> REFUSED, exit 3
#   sequence       reindex -> lint -> audit --quiet -> git add <explicit> -> commit
#                  -> push with rebase retry if a remote exists
#   nothing to do  prints NOTHING_TO_PUBLISH. If a remote exists and main is
#                  still ahead of origin/main (an earlier publish ended in
#                  NOT_PUSHED, or a chore commit was never pushed), the same
#                  push-with-retry runs for those commits, so a stranded
#                  commit does not wait for the next run that has new rows
#   remote auth    bin/git-remote-env.sh: prompts and editor askpass off, so a
#                  missing credential prints NOT_PUSHED fast instead of hanging
#                  the run; KB_GIT_TOKEN (from ~/.claude.env) is handed to
#                  git through a one-shot credential helper when set
#   run marker     .current-run (written by sync.sh) is cleared once the
#                  publish has succeeded or found nothing to do, so a read
#                  made before the next sync.sh is stamped "unknown" rather
#                  than the previous run's id. A
#                  REFUSED or failed publish leaves it alone: the run is not
#                  over.
#
# Never `git add -A`, never `git add .`, never a raw-git fallback.
#
# Exit codes: 0 published / nothing to do (LOCAL_ONLY, PUSHED, NOT_PUSHED,
# NOTHING_TO_PUBLISH), 2 a step in the sequence failed, 3 refused.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KB_BASENAME="ai-qa-agents-kb"

fail_refuse() { echo "REFUSED: $*" >&2; exit 3; }

TOP="$(git -C "$SCRIPT_DIR" rev-parse --show-toplevel 2>/dev/null || true)"
[ -n "$TOP" ] || fail_refuse "not inside a git repository ($SCRIPT_DIR)"
[ "$(basename "$TOP")" = "$KB_BASENAME" ] || \
  fail_refuse "toplevel basename is '$(basename "$TOP")', expected '$KB_BASENAME'"
cd "$TOP"

BRANCH="$(git symbolic-ref --short HEAD 2>/dev/null || true)"
[ "$BRANCH" = "main" ] || fail_refuse "branch is '${BRANCH:-<detached>}', expected 'main'"

# the commit author and every row's `author` come from this; git itself would
# only fail later, after reindex/lint/audit have run, with a cryptic ident error
[ -n "$(git config user.email 2>/dev/null || true)" ] || \
  fail_refuse "git config user.email is empty; set it before publishing (author and run_id derive from it)"

MODE="${KB_PUBLISH_MODE:-direct}"
[ "$MODE" = "direct" ] || fail_refuse "KB_PUBLISH_MODE '$MODE': only direct mode is implemented"

# --------------------------------------------------------------------------
# classify the working tree
# --------------------------------------------------------------------------

allowlisted_row_file() {
  case "$1" in
    ledger.jsonl|lifecycle.jsonl) return 0 ;;
    stats/*.jsonl) return 0 ;;
    *) return 1 ;;
  esac
}

# true when the committed blob is a byte-prefix of the working copy
is_append() {
  local f="$1" n
  git cat-file -e "HEAD:$f" 2>/dev/null || return 1
  n="$(git cat-file -s "HEAD:$f")"
  [ "$n" -eq 0 ] && return 0
  cmp -s -n "$n" <(git show "HEAD:$f") "$f"
}

STAGE=""
REFUSED=""
NSTAGE=0

while IFS= read -r -d '' entry; do
  st="${entry:0:2}"
  path="${entry:3}"
  x="${st:0:1}"
  y="${st:1:1}"

  if [ "$x" = "R" ] || [ "$x" = "C" ]; then
    IFS= read -r -d '' _old || true   # rename/copy emits the source path too
    REFUSED="$REFUSED$path (renamed/copied)
"
    continue
  fi

  if [ "$st" = "??" ] || [ "$x" = "A" ]; then
    case "$path" in
      facts/*)
        STAGE="$STAGE$path
"; NSTAGE=$((NSTAGE + 1)) ;;
      stats/*/*)
        REFUSED="$REFUSED$path (new file outside facts/; stats files live directly under stats/)
" ;;
      stats/*.jsonl)
        # an author's first run: the hit logger creates stats/<author>.jsonl,
        # and this is the only new file outside facts/ that may be published
        STAGE="$STAGE$path
"; NSTAGE=$((NSTAGE + 1)) ;;
      *)
        REFUSED="$REFUSED$path (new file outside facts/)
" ;;
    esac
    continue
  fi

  if [ "$x" = "M" ] || [ "$y" = "M" ]; then
    if allowlisted_row_file "$path"; then
      if is_append "$path"; then
        STAGE="$STAGE$path
"; NSTAGE=$((NSTAGE + 1))
      else
        REFUSED="$REFUSED$path (modified, not a byte-prefix append)
"
      fi
    else
      case "$path" in
        facts/*)
          # the permitted in-place edits: a `skills:` re-file and/or a
          # `verify:` re-verify, each with its lifecycle row
          if reason="$(python3 "$TOP/bin/refile-check.py" "$path" 2>&1 >/dev/null)"; then
            STAGE="$STAGE$path
"; NSTAGE=$((NSTAGE + 1))
          else
            REFUSED="$REFUSED$path (modified; ${reason#refile-check: "$path": })
"
          fi ;;
        *)
          REFUSED="$REFUSED$path (modified; only facts are added, rows are appended)
" ;;
      esac
    fi
    continue
  fi

  REFUSED="$REFUSED$path (status '$st')
"
done < <(git status --porcelain=v1 --untracked-files=all -z)

if [ -n "$REFUSED" ]; then
  echo "REFUSED: the working tree contains changes publish.sh will not stage:" >&2
  printf '%s' "$REFUSED" | sed 's/^/  /' >&2
  echo "Facts are write-once (except a \`skills:\` re-file or \`verify:\` re-verify with its lifecycle row) and rows are append-only; the only new file outside facts/ is an author's stats/<author>.jsonl (SCHEMA.md §4 publish.sh contract)." >&2
  exit 3
fi

clear_current_run() { rm -f "$TOP/.current-run"; }

# fetch, rebase onto origin/main, push; retry <=5 with 0.5-2s jitter. Prints
# PUSHED or NOT_PUSHED and always returns 0: a failed push never fails the run.
push_with_retry() {
  # shellcheck source=bin/git-remote-env.sh
  . "$TOP/bin/git-remote-env.sh"

  local attempt=1 jitter
  while [ "$attempt" -le 5 ]; do
    if git "${KB_GIT_REMOTE_OPTS[@]}" fetch --quiet origin main 2>/dev/null; then
      if ! git rebase --quiet origin/main >/dev/null 2>&1; then
        git rebase --abort >/dev/null 2>&1 || true
        echo "publish: rebase onto origin/main failed (attempt $attempt)" >&2
      elif git "${KB_GIT_REMOTE_OPTS[@]}" push --quiet origin main 2>/dev/null; then
        echo "PUSHED"
        return 0
      else
        echo "publish: push failed (attempt $attempt, auth: $KB_GIT_AUTH)" >&2
      fi
    else
      echo "publish: fetch failed (attempt $attempt, auth: $KB_GIT_AUTH)" >&2
    fi
    jitter="$(awk -v r="${RANDOM:-0}" 'BEGIN { printf "%.2f", 0.5 + (r % 1500) / 1000 }')"
    sleep "$jitter"
    attempt=$((attempt + 1))
  done

  if [ "$KB_GIT_AUTH" = "none" ]; then
    echo "publish: no KB_GIT_TOKEN in the environment and no usable credential helper; the commit is local" >&2
  fi
  echo "NOT_PUSHED"
  return 0
}

# nothing new to stage. Commits that an earlier publish could not push (or a
# chore commit made by hand and never pushed) are still pushed now, so the
# remote catches up on the next run instead of the next run with new rows.
nothing_to_publish() {
  local ahead
  clear_current_run
  echo "NOTHING_TO_PUBLISH"
  if git remote get-url origin >/dev/null 2>&1 && git rev-parse --verify -q origin/main >/dev/null 2>&1; then
    ahead="$(git rev-list --count origin/main..main 2>/dev/null || echo 0)"
    if [ "$ahead" -gt 0 ]; then
      echo "publish: $ahead local commit(s) not yet on origin/main; pushing"
      push_with_retry
    fi
  fi
  exit 0
}

if [ "$NSTAGE" -eq 0 ]; then
  nothing_to_publish
fi

# --------------------------------------------------------------------------
# sequence
# --------------------------------------------------------------------------

python3 "$TOP/bin/reindex.py" || { echo "publish: reindex.py failed" >&2; exit 2; }
python3 "$TOP/bin/lint.py" --all || { echo "publish: lint.py failed" >&2; exit 2; }
python3 "$TOP/bin/audit.py" --quiet || { echo "publish: audit.py failed" >&2; exit 2; }

while IFS= read -r p; do
  [ -n "$p" ] || continue
  git add -- "$p"
done <<EOF
$STAGE
EOF

RUN_ID="manual"
if [ -f "$TOP/.current-run" ]; then
  RUN_ID="$(head -n 1 "$TOP/.current-run" | tr -d '\r\n')"
  [ -n "$RUN_ID" ] || RUN_ID="manual"
fi

if git diff --cached --quiet; then
  nothing_to_publish
fi

git commit -q -m "kb: publish $RUN_ID ($NSTAGE paths)"
echo "committed $NSTAGE path(s) as $(git rev-parse --short HEAD)"
clear_current_run

# --------------------------------------------------------------------------
# remote
# --------------------------------------------------------------------------

if ! git remote get-url origin >/dev/null 2>&1; then
  echo "LOCAL_ONLY"
  exit 0
fi

push_with_retry
exit 0
