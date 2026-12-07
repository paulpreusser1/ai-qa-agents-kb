---
id: zero-rows-need-positive-control
scope: workflow
skills: [functional-test, test-plan-generate]
index_line: "0 rows; positive + negated counts add up yet both look wrong"
symptoms:
  - "status:archived returned 0 rows"
  - "N_positive + N_negated == N_all but values look off"
claim: "A zero-row or negated filter result is evidence only with the list's row count, both inequalities (N_positive < N_all, N_negated > 0) and a positive control on the same list"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-104
first_seen_run: PROJ-104-20260202-example
source: human
durability: permanent
unverifiable: "a rule about what counts as evidence; nothing in a repo or service settles it"
supersedes: null
nominate_canon: false
---
# Zero rows prove nothing on their own

## State the row count

Write the list's total row count next to every negative result. A list with zero to two local rows cannot discriminate at all: pick a data-rich list on the same code path, or seed data first.

## The complement identity is necessary, not sufficient

`N_negated == N_all - N_positive` should hold, but a filter that silently drops its term returns `N_all` for the positive and 0 for the negation, and the sum still closes. Assert both inequalities: `N_positive < N_all` and `N_negated > 0`.

The exception is a value that genuinely has no rows, where `N_positive == 0`. Then check that it is 0 and not `N_all`, and add a positive control: a value known to match, run on the same list.

## Confirm the filter applied

Before reading any count, confirm the URL or query actually changed. Summary badges such as "All 120" may ignore the active search (see `config/app.md` "Lists and counts"), so a badge that did not move is not a result.

Example: `status:archived` returning 0 rows on Projects is only meaningful if the list shows 120 rows unfiltered, a positive filter returns fewer than 120, and the negation returns more than 0.
