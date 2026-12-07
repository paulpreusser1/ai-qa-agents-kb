---
id: failed-verify-check-moved-symbol
scope: workflow
skills: [kb-maintain, capture-learnings]
index_line: "verify fails; the symbol it greps now lives in another file"
symptoms:
  - "verify exit 1: grep found nothing in the named file"
  - "git grep finds the symbol under another path"
claim: "A failing verify that names a file path often means the code moved, not that the claim is false, so kb-maintain greps the symbol across $APP_SRC_PATH and the default branch before marking a fact stale"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket:
first_seen_run: MAINT-20260525-example
source: human
durability: permanent
unverifiable: "a maintenance policy; the outcome depends on each fact's own check"
supersedes: null
nominate_canon: false
---
# A failed verify is not yet a false claim

Code gets refactored. A `verify` pinned to one file fails while the behaviour it checks is unchanged.

## Method

1. Search for the symbol: `git -C "$APP_SRC_PATH" grep -n "<symbol>"`.
2. Also search the default branch (`git grep <symbol> origin/HEAD`), since a feature branch may lack it.
3. Symbol still present and the claim still holds: record `confirm`, and update `verify:` with a `reverify` lifecycle row.
4. Symbol gone: read where the behaviour moved (three reads at most), then record `stale` or write a superseding fact.

## Capture side

Write `verify` against a symbol, not a line number or a deep file path, so a move does not break it.
