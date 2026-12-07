---
id: manual-job-trigger-drains-queue
scope: workflow
skills: [bug-reproduce, functional-test, evidence-gather]
index_line: "export or import sits at 'queued' forever; no error anywhere"
symptoms:
  - "job status stays \"queued\" for 10+ minutes"
  - "server error log has no entry for the job"
claim: "Background jobs in the local stack run only when the job runner is triggered, so a queued job needs the manual trigger from app.md 'Background jobs' before its result is judged"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-110
first_seen_run: PROJ-110-20260105-example
source: human
durability: environment
unverifiable: "needs the local stack's job runner; the trigger differs per app (config/app.md 'Background jobs')"
supersedes: null
nominate_canon: false
---
# Queued jobs need the manual trigger

A local stack often has no always-on job runner, so exports, imports and media jobs queue up and stay queued.

Method: run the manual trigger from `config/app.md` "Background jobs", then reload the view that showed the job. Judge the result only after that.
