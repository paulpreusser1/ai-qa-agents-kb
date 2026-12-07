---
id: bug-fix-needs-local-repro
scope: workflow
skills: [bug-fix-analyse, root-cause-analysis, bug-reproduce, orchestrator]
index_line: "/bug-fix wrote its own root cause; nobody reproduced the bug locally"
symptoms:
  - "rca.md has empty 'reproduce' and 'evidence' sections"
  - "local data has none of the records the ticket names"
claim: "When /bug-fix has no root cause from an earlier /bug-report run, nobody reproduced the bug, so the run seeds the minimum data and reproduces it locally before implementing"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-115
first_seen_run: PROJ-115-20260427-example
source: human
durability: permanent
unverifiable: "a policy about when to reproduce; no world state to measure"
supersedes: null
nominate_canon: false
---
# No earlier reproduction, no trustworthy root cause

A client-reported bug often lives on data the local stack does not have. A root cause written from the ticket text alone is a static code read.

Without a local reproduction, the browser check in the implement step has nothing that shows the bug, so its pass proves little.

## Method

Right after the root cause, seed the minimum data (route per `config/app.md` "Test data and seeding", otherwise ask the user) and reproduce. If that is impossible, say so in the PR description instead of implying the fix was verified.
