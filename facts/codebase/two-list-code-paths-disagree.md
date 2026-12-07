---
id: two-list-code-paths-disagree
scope: codebase
skills: [functional-test, test-plan-generate, regression-scope, root-cause-analysis, bug-fix-analyse]
index_line: "same list query gives different rows depending on the backend"
symptoms:
  - "change works with search index off, fails with it on"
  - "same filter: 14 rows in the UI, 9 rows via the API"
claim: "A list can be served by two independent code paths (a search index or a direct database query) chosen at request time, and they can return different rows for the same query"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-120
first_seen_run: PROJ-120-20260601-example
source: human
durability: product
verify: |
  git grep -qiE 'elasticsearch|opensearch|meilisearch|typesense|algolia|solr' -- .
supersedes: null
nominate_canon: false
---
# One list, two code paths

The two paths are separate code, not one core with two backends, so a change can land on only one of them.

An environment whose search index was never built silently uses the database path. A fix verified there may still be broken on the shipped path, and the reverse.

## Method

- Find out which path served the result: a request flag, a log line, or the index state.
- Test the path the diff touched.
- If the app lets you force a path, test both.

## About the verify

The `verify` checks only the premise, that the codebase talks to a search engine at all. On an app without one it fails, and this fact does not apply.
