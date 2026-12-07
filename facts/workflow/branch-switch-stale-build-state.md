---
id: branch-switch-stale-build-state
scope: workflow
skills: [bug-reproduce, app-navigate, functional-test, root-cause-analysis, orchestrator]
index_line: "error appears right after a branch switch or pull; fine before"
symptoms:
  - "'Cannot find module' right after git checkout"
  - "HTTP 500 on every page after git pull"
claim: "An error that first appears right after a branch switch or pull is stale build, dependency or cache state until the steps in app.md 'After a branch switch' have run and the error survives a retest"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-108
first_seen_run: PROJ-108-20260302-example
source: human
durability: environment
unverifiable: "needs the local stack right after a branch switch; the reset steps differ per app (config/app.md 'After a branch switch')"
supersedes: null
nominate_canon: false
---
# Errors right after a branch switch are environment first

Typical shapes: a missing module or class error, a dependency lock file that is ahead of the installed packages, a compiled container image or build cache that still serves code the branch deleted.

A bug reproduced in this state is an environment fault. Filing it wastes a developer's day.

## Method

1. Run `config/app.md` "After a branch switch".
2. Reload and retest.
3. Only an error that survives is a candidate defect.
4. Also prove the running app serves the branch under test, not an older build.

Related: `retest-checkout-behind-remote`.
