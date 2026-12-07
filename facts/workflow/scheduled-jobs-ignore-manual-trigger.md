---
id: scheduled-jobs-ignore-manual-trigger
scope: workflow
skills: [bug-reproduce, functional-test, test-plan-generate, evidence-gather, orchestrator]
index_line: "manual job trigger ran; the scheduled task still did not run"
symptoms:
  - "queue drained by the trigger; nightly task unchanged"
  - "scheduled task 'next run' time still in the future"
claim: "A manual trigger runs queued jobs but not scheduled tasks before their due time; the two are gated separately, so a scheduled task is tested by moving its due time or waiting for it"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-111
first_seen_run: PROJ-111-20260316-example
source: human
durability: environment
unverifiable: "needs the local stack's job runner and scheduler; the gates differ per app (config/app.md 'Background jobs')"
supersedes: manual-job-trigger-drains-queue
nominate_canon: false
---
# Scheduled tasks are gated separately from queued jobs

There are two kinds of background work, and the manual trigger reaches only one of them.

| Kind | Example | Reached by the manual trigger |
|---|---|---|
| queued job | export, import, media processing | yes |
| scheduled task | hourly digest, nightly cleanup | no, not before its due time |

The older fact `manual-job-trigger-drains-queue` implied that one trigger runs everything. The queued half still holds; the scheduled half is what it missed, which is why this fact supersedes it.

## Method

`config/app.md` "Background jobs" should name how to rewind a task's due time. If the app offers none, mark the scenario `blocked-env` instead of re-triggering in a loop that cannot succeed.
