---
id: reused-plan-predates-ticket-edits
scope: workflow
skills: [test-plan-generate, jira-read, orchestrator]
index_line: "reused test plan asserts premises the ticket no longer has"
symptoms:
  - "test-plan.md dated before the ticket's last update"
  - "plan scenario contradicts a newer ticket comment"
claim: "A plan written by /create-test-cases before development is reused by /qa-review on its file name alone, so the reuse step compares the plan's date with the ticket's last update and regenerates or patches stale scenarios"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-117
first_seen_run: PROJ-117-20260511-example
source: human
durability: permanent
unverifiable: "needs the live Jira ticket's edit history next to the local plan file"
supersedes: null
nominate_canon: false
---
# A reused plan can be well formed and wrong

`/create-test-cases` writes the plan up front so the developer can see it. `/qa-review` picks it up later. Between the two, the PR and ticket comments may have changed the scope.

Nothing in the run compares the two, so the reused plan looks fine and tests the wrong thing.

## Method

Compare `updated` on the ticket with the plan's date. If the ticket is newer, re-read the acceptance criteria and comments, and mark each scenario that changed, then regenerate or patch those scenarios.
