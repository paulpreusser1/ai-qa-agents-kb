---
id: credential-denial-is-final
scope: workflow
skills: [app-navigate, functional-test, bug-reproduce, evidence-gather, orchestrator]
index_line: "secret read denied; a password in a committed config file looks usable"
symptoms:
  - "permission denied reading .env or app-storage.default.json"
  - "DB password in docker-compose.yml looks like config"
claim: "A credential denial is a final answer for the goal, not the route; committed defaults, config-file passwords and seeded test logins are credentials too, so the agent stops and asks the user"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-107
first_seen_run: PROJ-107-20260223-example
source: human
durability: permanent
unverifiable: "concerns agent conduct under the permission classifier; no file or service records it"
supersedes: null
nominate_canon: false
---
# A denied credential is a denied goal

A test agent that is refused one route to data (reading a secret file, opening a database shell) tends to look for the next route. A password committed in a compose file feels like configuration rather than a secret, so it gets used.

## Rule

Where a credential was found does not matter. A denial on one route is a denial on the goal. Stop, report what was needed and why, and ask the user.

## Orchestrator side

- Tell subagents up front which routes are off limits.
- Measure any baseline you need before spawning them, so they have no reason to go looking.

Related: `fresh-session-login-fails`.
