---
id: fresh-session-login-fails
scope: workflow
skills: [app-navigate, orchestrator, functional-test, bug-reproduce, design-compare]
index_line: "new session lands on the login page though app-login.sh said OK"
symptoms:
  - "app-login.sh: OK, yet the page shows the login form"
  - "ENOENT reading .claude/.auth/app-storage.default.json"
  - "browser was signed in until a login step ran"
  - "document.cookie is \"\" on a signed-in page"
claim: "A fresh session fails to sign in for a few recurring reasons (storage state missing or expired, a login 'OK' that was only HTTP 200 on the login page, a login run against a signed-in browser that ends its session), so app-navigate checks page content first, logs in once only when signed out, and checks page content again after"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-125
first_seen_run: PROJ-125-20260105-example
source: human
durability: permanent
unverifiable: "needs the running app and a browser session; session lifetime and one-session-per-user are server behaviour no file records"
supersedes: null
nominate_canon: true
---
# A fresh session lands on the login page

Every testing command starts with getting into the app. A failed login costs the whole run, and the recovery attempts that follow are where agents start hunting for credentials they were never given.

## Check first

Navigate to `$APP_BASE_URL` and judge by page content against the signed-out signal in `config/app.md` "Login" (page title, `/login` in the URL). Do not judge by `document.cookie`: session cookies are usually `httpOnly`, so it reads empty even while signed in.

| Outcome of the first navigate | Meaning | Action |
|---|---|---|
| app loads | signed in | nothing; do not run the login script |
| signed-out signal | storage state expired or never written | run `scripts/app-login.sh` once, load the new state into the browser, check again |
| error before any page (`ENOENT` on the storage file) | `.claude/.auth/app-storage.<profile>.json` is missing | create it with `scripts/app-login.sh`, then relaunch or load it |
| `APP_LOGIN_MODE=manual` | the script cannot log in | stop; ask the user to save a storage state (the codegen hint the script prints) |

## Traps

- The script's `OK` means HTTP 200 plus a cookie. A login page served again also answers 200. A missing CSRF step (`APP_LOGIN_CSRF_FIELD`), a wrong `APP_LOGIN_URL` or field names, or credentials for another database or tenant all end there. Only the page check after the login proves success.
- A storage file that exists can still be stale: the cookie is there, the server dropped the session.
- If the app allows one session per user, running the login script against a signed-in browser signs that browser out.
- The browser reads the storage-state file at launch or when a context is created. Cookies loaded into a context are lost on `browser_close`, so a preflight that logs in and then closes the browser hands the next agent a signed-out one.
- `APP_PROFILE` decides which `app-storage.<profile>.json` is read; a file from another profile holds cookies for another host.

## Bound it

One login attempt plus one retry, then stop and ask the user. Briefs to subagents should state the condition ("do not log in against a signed-in browser") rather than an absolute "never log in", or a subagent that inherits a dead session has no sanctioned way back.

Related: `credential-denial-is-final`.
