---
id: retest-checkout-behind-remote
scope: workflow
skills: [orchestrator, diff-analyse, functional-test, test-plan-generate]
index_line: "retest says fix missing; branch checks pass; tree never fetched"
symptoms:
  - "'git status -sb' shows no [behind N] before a fetch"
  - "retest reports defects the PR already corrects"
claim: "Branch-name and HEAD-based checks pass on a working tree that is behind its remote, so a retest fetches and confirms the source branch is not behind before measuring anything"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-106
first_seen_run: PROJ-106-20260216-example
source: human
durability: permanent
verify: |
  t=$(mktemp -d) && cd "$t" && g() { git -c user.name=x -c user.email=x@example.com "$@"; } \
    && g init -q --bare -b main r.git && g clone -q r.git a 2>/dev/null \
    && (cd a && g commit -q --allow-empty -m one && g push -q origin HEAD:main 2>/dev/null) \
    && g clone -q r.git b 2>/dev/null \
    && (cd a && g commit -q --allow-empty -m two && g push -q origin HEAD:main 2>/dev/null) \
    && cd b && ! g status -sb | head -1 | grep -q behind \
    && g fetch -q && g status -sb | head -1 | grep -q 'behind 1'; r=$?; rm -rf "$t"; exit $r
supersedes: null
nominate_canon: false
---
# A retest on a checkout that lags its remote

A ticket-key branch check asks "is this the right branch?". A served-code check asks "does the app serve this checkout?". Both measure `HEAD`, and `HEAD` is exactly what is stale. The retest then measures pre-fix code and contradicts a fix that is in fact correct.

## Check before any measurement

    git -C "$APP_SRC_PATH" fetch --quiet
    git -C "$APP_SRC_PATH" status -sb | head -1

If the line shows `[behind N]`, stop and ask the user to pull, then run `config/app.md` "After a branch switch".

## About the verify

The `verify` rebuilds the mechanism in a throwaway repo: the status line shows no "behind" until a fetch has run. It needs git 2.28 or newer and works under bash and zsh.

Related: `branch-switch-stale-build-state`.
