# SCHEMA — ai-qa-agents-kb

This file is the schema the scripts in `bin/` are written against. The lint checklist at the
end is the mechanical reading of these rules; if the two ever disagree, fix the checklist.

Two invariants hold everywhere below:

- **Facts are write-once, with two filing exceptions.** A fact file is created and its `id`,
  `index_line`, `symptoms`, `claim`, every other frontmatter field and the body are never
  edited. A correction to any of those is a *new* fact carrying `supersedes: <old-id>`; the old
  file is left exactly as it was. Exactly two fields may change in place, because neither
  asserts anything about the world and both are routinely unknowable when the fact is written:

  | Field | What it is | Row appended |
  |---|---|---|
  | `skills:` | which index shards the fact is filed under | `refile` |
  | `verify:` | the re-check command `/kb-maintain` runs | `reverify` |
  | `unverifiable:` | why no such re-check is possible | `reverify` |

  Every such change appends the matching row to `lifecycle.jsonl`, naming the fact and the old
  and new values in `evidence`. An edit touching more than one field needs a row per field,
  except that `verify:` and `unverifiable:` share the `reverify` event and a swap between them
  is one row.
  `bin/refile-check.py` is the gate. `verify:` is editable so a fact whose claim was never given
  a check can be made re-checkable without a superseding file; `unverifiable:` exists so
  maintenance does not spend its budget on facts no shell command could ever settle.

  `verify:` and `unverifiable:` are one decision with two outcomes and are **mutually
  exclusive** — lint errors when both are set. Setting neither is permitted and warns: it means
  nobody has decided yet.
  `unverifiable:` names the instrument that would be needed and why it is out of reach
  ("needs a write to a real Jira ticket"), never merely that checking is hard. Do not satisfy
  `verify:` with a command that greps our own skills or rules files: it passes for as long as
  the sentence stays written, so it reports confidence in our documentation, not in the world.
- **Rows are append-only.** `ledger.jsonl`, `lifecycle.jsonl` and `stats/*.jsonl` only ever
  grow at the end. `bin/publish.sh` enforces both, and refuses (exit 3) otherwise.

---

## 1. Fact schema (write-once)

```yaml
---
id: example-zero-row-needs-control  # slug, unique, never reused
scope: workflow                      # workflow | codebase
skills: [functional-test, test-plan-generate]   # mutable; a change = a `refile` row
index_line: "zero rows returned; counts sum but both look wrong"   # ≤100 chars incl. id column; REQUIRED
symptoms:                            # what was seen BEFORE the cause was known; ≤60 chars each;
  - "filter returned zero rows"      # no fix vocabulary; ≥1 literal greppable string
  - "total-count attribute disagrees with text"
claim: "A zero-row filter result proves nothing without a positive control"
author: example
observed_on: local-app-default/devbox@a1b2c3d   # local-app-${APP_PROFILE:-default}/<hostname -s>@<sha>; blank allowed
ticket: PROJ-123                        # blank allowed; ticket_confidence: high|low when derived
first_seen_run: PROJ-123-20260101-jdoe
source: capture | migration | backfill | human   # migration/backfill: bulk imports
durability: permanent | product | environment
verify: |                                # shell check, exit 0 = still true; mutually
  grep -q "applyDefaultScope" src/lists/ProjectListQuery.ts   # exclusive with
unverifiable: ""                         # unverifiable: — set exactly one of the two.
                                         # e.g. "needs a write to a real Jira ticket"
supersedes: null                         # forward pointer only; the OLD fact is never edited
nominate_canon: false                    # capture-learnings may set true
---
# Title
Body. No length cap. Full method lives here.
```

Not stored in the file: `status`, `superseded_by`, `in_canon`, `last_confirmed`, `first_seen`.
All of those are derived by folding `lifecycle.jsonl`.

## 2. Row schemas (all append-only, all rows unique by construction via `uuid`)

```
ledger.jsonl     {"uuid","ts","run_id","author","action":"add|park|drop|merge|recurrence|flag|none","target","entry","category","source","skill","dedupe_checked":[ids]}
lifecycle.jsonl  {"uuid","ts","run_id","author","fact","event":"archive|unarchive|promote|demote|supersede|confirm|stale|refile|reverify","by":"audit|maintain|human|migration","evidence":"..."}
stats/<a>.jsonl  {"uuid","ts","run_id","author","event":"hit|shard|canon","fact"|"shard"|"canon_id","agent":"sub|unknown","tool":"Read|hook"}
```

Effective state of a fact = last state-bearing lifecycle event, default `active`. `refile`
and `reverify` bear no state. `refile`: `{"fact":"<id>","event":"refile","by":"human|maintain",
"evidence":"skills: [a, b] -> [a, b, orchestrator]"}` records a `skills:` change and nothing
else. `reverify`: `{"fact":"<id>","event":"reverify","by":"human|maintain","evidence":"verify:
'' -> 'grep -q applyDefaultScope src/lists/ProjectListQuery.ts'"}` records a `verify:` change and nothing else.
`confirmed` is derived (hits in ≥2 distinct `run_id`s), never stored.

`stats` rows: `agent` is `sub` on positive proof (a `/subagents/` transcript path or an
`agent_id`/`agent_type` key in the hook payload) and `unknown` otherwise. It is never `main` —
nothing in a `PostToolUse` payload proves that, and asserting it would be wrong.
`main` stays in the lint enum for compatibility. A `transcript` basename (and
`agent_id`/`agent_type` when present) is carried as a diagnostic. `run_id` is `unknown` for any read made before `sync.sh` or
after `publish.sh` in a session — `.current-run` exists only between the two.

The run denominator (`distinct run_ids` in `promotions/pending.md`) counts only ids of the shape
`<TICKET>-<YYYYMMDD>-<author>` (`^[A-Z][A-Z0-9]*-\d+-\d{8}-[a-z0-9._-]+$`) appearing in
`stats/*.jsonl`. Setup sessions (`SETUP-20260101-jdoe`, no ticket number) and `unknown` are not runs. A hit under `run_id: unknown` is still a hit.

## 3. Index format

`index/<skill>.md`: header line with count and timestamp, then `<scope>/<id> | <index_line>`,
one per active fact whose `skills` includes the shard. The prefix is the fact's directory under
`facts/`, so the body of `codebase/example-list-default-filter | …` is
`facts/codebase/example-list-default-filter.md` with no guessing. Every known skill gets a shard, even empty. The 100-char cap measures the
**authored** part `<id> | <index_line>` and is a **hard reindex failure**; the scope prefix is
added at render time and not counted, so a rendered line may reach 109 characters.
`index/codebase.md` = all `scope: codebase`. `ARCHIVE.md` = all archived. `ROUTER.md` lists shards with
counts. `reindex.py` warns on near-identical index lines (normalised Jaccard ≥0.8) and refuses
on duplicate `id` or missing `index_line`.

## 4. `publish.sh` contract (direct mode)

```
preconditions  cwd toplevel basename == ai-qa-agents-kb; branch == main;
               git config user.email non-empty (sync.sh refuses on the same test)
stage rules    A under facts/  → ok
               A stats/<author>.jsonl (directly under stats/) → ok: an author's first
                 run creates the file; it is the only new path outside facts/
               M under facts/ → ok only if bin/refile-check.py accepts it: the diff is
                 confined to the `skills:` list AND lifecycle.jsonl gained a
                 {"fact": <id>, "event": "refile"} and/or "reverify" row per
                 changed key, in the same publish
               M on {ledger.jsonl, lifecycle.jsonl, stats/*.jsonl} → ok only if
                 git show HEAD:<f> is a byte-prefix of the working copy (true append)
               anything else → refuse, exit 3, print the offending paths
sequence       reindex.py → lint.py → audit.py --quiet → git add <explicit paths> → commit
               → on success (or nothing to do) remove .current-run
               → if remote: fetch, rebase origin/main, push; retry ≤5 with 0.5–2s jitter
               → on exhaustion: keep local commit, print NOT_PUSHED, exit 0
               → if no remote: print LOCAL_ONLY, exit 0
nothing to do  print NOTHING_TO_PUBLISH, remove .current-run, exit 0. If a remote exists
               and main is ahead of origin/main (an earlier NOT_PUSHED, or a hand-made
               chore commit), the same fetch-rebase-push-retry runs for those commits
               and prints PUSHED / NOT_PUSHED after it
never          git add -A / git add . ; any write outside the KB; fall back to raw git
modes          KB_PUBLISH_MODE=direct (default; the only mode implemented)
```

---

## Lint checklist (what `bin/lint.py` actually enforces)

### Per fact file

Errors (exit 1):

- [ ] frontmatter parses as the flat YAML subset above (`bin/kblib.py`)
- [ ] required fields present and non-empty: `id`, `scope`, `skills`, `index_line`,
      `symptoms`, `claim`, `author`, `source`, `durability`
- [ ] `id` matches `^[a-z0-9][a-z0-9-]*$`
- [ ] `id` equals the filename stem
- [ ] `id` is unique across the whole tree
- [ ] `scope` ∈ {`workflow`, `codebase`}
- [ ] a file under `facts/codebase/` has `scope: codebase`, one under `facts/workflow/` has
      `scope: workflow`
- [ ] every entry of `skills` appears in `bin/skills.txt`
- [ ] the rendered index line `<id> | <index_line>` is ≤100 characters
- [ ] ≥1 symptom, each ≤60 characters
- [ ] at least one symptom contains a literal greppable token — a quoted string, an identifier
      with `_`/`-`/`.` or camelCase, a number, or a path fragment
- [ ] `source` ∈ {`capture`, `migration`, `backfill`, `human`}
- [ ] `durability` ∈ {`permanent`, `product`, `environment`}
- [ ] `ticket_confidence`, when present, ∈ {`high`, `low`}
- [ ] `nominate_canon`, when present, is a boolean
- [ ] `verify` and `unverifiable` are not both non-empty

Warnings (exit 0, printed to stderr):

- a symptom containing fix vocabulary as a whole word (`fix`, `should`, `must`, `always`,
  `never`, `instead`, `use`, `solution`, `workaround`) — symptoms record what was *seen*, before
  the cause was known, not the remedy. Whole-word: `cause` and `because` do not trip `use`,
  `prefix` does not trip `fix`. A quoted error string that happens to contain one is accepted.
- an unknown frontmatter key
- an empty body
- neither `verify` nor `unverifiable` set — `/kb-maintain` cannot route the fact, so it lands in
  the expensive branch every pass. Warning, not an error.

### Per jsonl row

- [ ] every non-blank line is a JSON object
- [ ] every row has a `uuid`, unique within its file
- [ ] `ledger.jsonl`: `action` ∈ {`add`, `park`, `drop`, `merge`, `recurrence`, `flag`, `none`}
- [ ] `lifecycle.jsonl`: `fact` present; `event` ∈ {`archive`, `unarchive`, `promote`, `demote`,
      `supersede`, `confirm`, `stale`, `refile`, `reverify`}; `by` ∈ {`audit`, `maintain`,
      `human`, `migration`}
- [ ] `lifecycle.jsonl`: a `refile` or `reverify` row carries a non-empty `evidence` (warning
      otherwise)
- [ ] `stats/*.jsonl`: `event` ∈ {`hit`, `shard`, `canon`}; `agent` ∈ {`main`, `sub`, `unknown`}
      when present; `tool` ∈ {`Read`, `hook`} when present

## Folding rules

- Effective fact state = the last `lifecycle.jsonl` event naming it; default `active`.
- `archive` and `stale` → archived. `supersede` names the **old** fact and archives it.
  `unarchive`, `promote`, `demote`, `confirm` → active. `refile` and `reverify` → **no
  change**: an archived
  fact that is re-filed stays archived, an active one stays active.
- A `supersedes: <id>` pointer in the frontmatter of a newer fact also archives `<id>`
  (the old file is never edited, so this is the only marker on it).
- `confirmed` = hits recorded in ≥2 distinct `run_id`s. Derived at audit time, never stored.
  With `KB_TEAM_MODE=1` in the environment the two runs must also come from two distinct
  `author`s; `pending.md` states the mode in its footer.
- Concurrent publishes: `ledger.jsonl`, `lifecycle.jsonl` and `stats/*.jsonl` carry
  `merge=union` in `.gitattributes`, so the rebase inside `publish.sh` keeps both sides'
  appended rows and the rebased commit is still a byte-prefix append.
- A `recurrence` ledger row credits its `target` only. `dedupe_checked` is what the row was
  compared against, never what recurred. A `target` that is a canon file path (contains `/` or
  ends in `.md`) is folded under its own heading, *Recurrences against canon files*.
- Canon is **not** ranked, displaced or demoted by the hit count of the fact it points at.
  A working canon entry prevents the surprise that would cause a fact read,
  so zero hits means it works. The one automatic canon signal is a recurrence.
