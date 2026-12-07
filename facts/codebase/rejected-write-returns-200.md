---
id: rejected-write-returns-200
scope: codebase
skills: [functional-test, bug-reproduce, evidence-gather, bug-evidence]
index_line: "write with a bad CSRF token returns HTTP 200 and an HTML page"
symptoms:
  - "POST returned 200; nothing changed in the data"
  - "response body starts with <!DOCTYPE html>"
claim: "A write the app rejects (bad CSRF token, expired session) can still answer HTTP 200 with an HTML page, so a probe asserts on the response body and the data, not on the status code"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-124
first_seen_run: PROJ-124-20260629-example
source: human
durability: product
unverifiable: "needs a POST against the running app with a deliberately wrong token"
supersedes: null
nominate_canon: true
---
# A 200 is not proof the write happened

This cuts both ways: a probe that was expected to be refused reads as accepted, and a probe that really was accepted reads exactly the same.

## Method

- Read the token from the page instead of guessing it.
- Read the response body as text, not JSON; it may be an HTML page.
- Confirm the write by reading the data back.

Status code alone never proves a write.
