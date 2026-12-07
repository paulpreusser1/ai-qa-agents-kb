#!/usr/bin/env bash
# check-append.sh <before_sha> <after_sha>
#
# The CI half of the publish.sh stage rules (SCHEMA.md §4 publish.sh contract): over a range of
# commits, every path must be either
#   * an addition (A) - anywhere, facts are write-once so they may only appear;
#   * a modification (M) of ledger.jsonl / lifecycle.jsonl / stats/*.jsonl that
#     is a true byte-prefix append;
#   * a modification (M) under facts/ that bin/refile-check.py accepts: only
#     the `skills:` list and/or the `verify:` command changed, and lifecycle.jsonl
#     gained the matching `refile` / `reverify` row for each.
# Deletions, renames and any other modification fail the job.
#
# Scaffold paths (bin/, tests/, README.md, SCHEMA.md, dotfiles) are exempt: they
# are ordinary code and change normally.

set -euo pipefail

BEFORE="${1:?usage: check-append.sh <before_sha> <after_sha>}"
AFTER="${2:?usage: check-append.sh <before_sha> <after_sha>}"

# all-zero sha means "first commit on the branch": nothing to compare against
case "$BEFORE" in
  0000000*) echo "check-append: no before-sha, skipping"; exit 0 ;;
esac

status=0

is_scaffold() {
  case "$1" in
    bin/*|tests/*|README.md|SCHEMA.md|.gitignore|.gitattributes|.github/*) return 0 ;;
    *) return 1 ;;
  esac
}

is_row_file() {
  case "$1" in
    ledger.jsonl|lifecycle.jsonl|stats/*.jsonl) return 0 ;;
    *) return 1 ;;
  esac
}

while IFS=$'\t' read -r code path rest; do
  [ -n "${code:-}" ] || continue
  case "$code" in
    A) continue ;;
    M)
      if is_scaffold "$path"; then continue; fi
      if ! is_row_file "$path"; then
        case "$path" in
          facts/*)
            if python3 bin/refile-check.py "$path" --old "$BEFORE" --new "$AFTER" >/dev/null; then
              continue
            fi
            echo "FAIL $path modified: not a permitted \`skills:\`/\`verify:\` edit (see refile-check above)" >&2
            status=1
            continue ;;
        esac
        echo "FAIL $path modified: only rows may change, facts are write-once" >&2
        status=1
        continue
      fi
      n="$(git cat-file -s "$BEFORE:$path" 2>/dev/null || echo 0)"
      if [ "$n" -gt 0 ] && ! cmp -s -n "$n" <(git show "$BEFORE:$path") <(git show "$AFTER:$path"); then
        echo "FAIL $path modified but the previous content is not a prefix (not an append)" >&2
        status=1
      fi
      ;;
    D)
      if is_scaffold "$path"; then continue; fi
      echo "FAIL $path deleted: nothing is deleted from the KB" >&2
      status=1
      ;;
    *)
      if is_scaffold "$path"; then continue; fi
      echo "FAIL $path has status '$code' (rename/copy/type change not allowed)" >&2
      status=1
      ;;
  esac
done < <(git diff --name-status "$BEFORE" "$AFTER")

if [ "$status" -eq 0 ]; then
  echo "check-append: ok"
fi
exit "$status"
