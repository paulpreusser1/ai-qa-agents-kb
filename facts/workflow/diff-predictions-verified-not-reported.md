---
id: diff-predictions-verified-not-reported
scope: workflow
skills: [diff-analyse, test-plan-generate, functional-test, orchestrator]
index_line: "verdict echoes the diff analysis; no measured value"
symptoms:
  - "verdict text matches diff-analysis wording line by line"
  - "PASS with no count, screenshot or response body"
claim: "Diff-analysis predictions are handed to test agents as things to verify, never as results, because an agent handed a prediction echoes it back as a measurement"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-105
first_seen_run: PROJ-105-20260209-example
source: human
durability: permanent
unverifiable: "concerns how agents are briefed; there is no world state to measure"
supersedes: null
nominate_canon: false
---
# Predictions are hypotheses, not results

Diff analysis can predict outcomes, for example "the export now includes archived projects". Passed to a test agent as plain context, the prediction tends to come back as a verdict with nothing measured behind it.

## What to do in the briefing

- Present each prediction as something to verify.
- Say explicitly that a result that differs from the prediction is the more interesting finding.
- Require an observed value (a count, a screenshot, a response body) next to every verdict.

A PASS with no observed value should be sent back, not accepted.
