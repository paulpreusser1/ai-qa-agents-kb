# ai-qa-agents-kb

The knowledge base the QA agent workflows in `ai-qa-agents` read from and
write to. One fact per file, an index the agents grep, and append-only rows recording what was
captured, decided and read.

`ai-qa-agents` keeps the **canon** — the handful of rules that must load unconditionally, in
`.claude/rules/`. This repo keeps the **facts** — everything else, retrieved on demand through
`index/<skill>.md`.

Two invariants, enforced by `bin/publish.sh`:

- **Facts are write-once.** Never edit a fact file. A correction is a new fact with
  `supersedes: <old-id>` (see [Correcting a fact](#correcting-a-fact)).
- **Rows are append-only.** `ledger.jsonl`, `lifecycle.jsonl` and `stats/<author>.jsonl` only
  ever grow at the end.

See [SCHEMA.md](SCHEMA.md) for the fact and row schemas, the index format and the publish
contract.

## Setup (about 15 minutes)

```sh
git clone https://github.com/<owner>/ai-qa-agents-kb.git ~/Projects/ai-qa-agents-kb
```

The folder **must** be named `ai-qa-agents-kb`: every script checks that basename and never the
remote URL. Then, in order:

1. **Point the workflows at it.** In `~/.claude.env`:
   `export QA_AGENTS_KB_PATH=$HOME/Projects/ai-qa-agents-kb`. (If it is unset, the workflow
   repo looks for `../ai-qa-agents-kb` next to itself.)
2. **Let the agent write here.** In `~/.claude/settings.json`, add that same path to
   `sandbox.filesystem.allowWrite`. Without it every publish and every hit row is silently
   blocked.
3. **Allow the three scripts.** The hooks ship in `ai-qa-agents/.claude/settings.json`, so
   they arrive with the clone. What is left is three permission entries, because each carries
   your own KB path. Add them to `ai-qa-agents/.claude/settings.local.json` under
   `permissions.allow`:

   ```json
   "Bash(bash /path/to/ai-qa-agents-kb/bin/publish.sh*)",
   "Bash(bash /path/to/ai-qa-agents-kb/bin/sync.sh*)",
   "Bash(python3 /path/to/ai-qa-agents-kb/bin/reindex.py*)"
   ```

   Without them every sync and publish stops for a permission prompt mid-run.
4. **Push token (optional).** To push to GitHub, create a fine-grained personal access token
   limited to this repo with **Contents: read and write**, and put it in `~/.claude.env` as
   `export KB_GIT_TOKEN=...` (details under [Remote and credentials](#remote-and-credentials)).
   Without it the KB works locally and publishes print `NOT_PUSHED`.
5. **Git identity.** `git config user.email` must be set. Your `author` on every row, the
   `run_id` of every run and the publish commit's author all derive from it; `sync.sh` and
   `publish.sh` refuse to run while it is empty.
6. **Check.** From this repo:

   ```sh
   bash bin/sync.sh SETUP-$(date +%Y%m%d)-$(git config user.email | cut -d@ -f1)
   ```

   `KB_OK <n>` means the KB is found, indexed and ready. `KB_ABSENT` means the folder name or
   `QA_AGENTS_KB_PATH` is wrong. Then remove the marker it wrote: `rm .current-run`.

Nothing else is pre-created. Your `stats/<author>.jsonl` is born on your first real run (the hit
logger creates it) and is published with that run; a new stats file directly under `stats/` is
the one new path outside `facts/` that `publish.sh` accepts.

## Daily use

The workflow commands in `ai-qa-agents` call both of these themselves; you run them by
hand only when something went wrong mid-run.

```sh
bash bin/sync.sh PROJ-123-20260101-jdoe   # start of every run
bash bin/publish.sh                       # end of every run
```

`sync.sh` pulls (if there is a remote), regenerates `index/`, writes `.current-run` for the
hooks, and prints `KB_OK <n>` or `KB_ABSENT`. `publish.sh` classifies the working tree,
refuses anything that is not an added fact, a new stats file or an appended row (exit 3), then
reindexes, lints, audits and commits. With no remote it prints `LOCAL_ONLY` and exits 0 — a run
is never failed by the KB. With a remote it prints `PUSHED`, or `NOT_PUSHED` after five
rebase-and-push attempts (the commit stays local and goes out with the next publish, even one
that has nothing new to stage).

Two people publishing at the same time is fine. The row files carry `merge=union` in
`.gitattributes`, so when the second publish rebases over the first, both sets of appended rows
survive and the result is still a clean append (`tests/test_publish.py::TestTeam` proves it
with two clones).

## Reading `promotions/pending.md`

`publish.sh` regenerates this file at the end of every run (it is gitignored; run
`python3 bin/audit.py` to refresh it by hand). Everything in it is a **proposal** for a human;
the only thing the audit ever does on its own is un-archive a fact that recurred. Every number
derived from hits is a floor: only `Read` is instrumented, so a fact reached by `grep` or
auto-attach leaves no row.

| Heading | What it means | What you do |
|---|---|---|
| **Promote** | A fact was nominated for canon, or was confirmed in two runs and then recurred anyway. The block names the target canon file, prints the literal text to paste and the file's remaining token headroom. | If it FITS, paste the text into the named `.claude/rules/…` file in `ai-qa-agents` and append a `promote` row to `lifecycle.jsonl`. If it does not fit, pick an alternative target or leave it; never evict another entry to make room. |
| **Archive proposals** | An active fact had zero hit rows across 20 dated runs since it was written and never recurred. | Confirm it really went unread (floor caveat), then append an `archive` row. Canon-pointed facts are never proposed. |
| **Index line bugs (unconfirmed)** | A recurrence was logged in a run whose stats rows never show the fact being read, or an agent flagged an `index/` shard directly. | Check by hand. A wording miss → superseding fact with a better `index_line`. A routing miss → `refile` row adding the skill to the fact's `skills:`. |
| **Duplicates** | Two active facts sharing a skill have near-identical index lines. | Supersede one of them, or leave a note; the audit will keep listing them. |
| **Recurrences** | The same friction came back after a fact existed. Marks say when the fact is canon-pointed, superseded, or `permanent`. | Read the fact; decide whether it is wrong (supersede), badly routed (refile) or canon-worthy (a Promote block will follow). |
| **Recurrences against canon files** | A recurrence targeted a canon file rather than a fact. | The canon entry did not prevent the surprise: rewrite it in `ai-qa-agents`. |
| **Non-conforming commits** | Commits on `main` touching paths outside the publish rules. Every `chore:` commit on `bin/`, `tests/` or the docs lands here by construction. | Nothing for those. Anything else listed is a raw-git edit of a fact or row and needs a look. |
| **Maintenance due** | `kb-maintain` has not run for 30 days (or ever), or a recurrence names a `permanent` fact. | Run `/kb-maintain` in `ai-qa-agents`. |

Lifecycle rows you append by hand are ordinary JSON lines (schema in SCHEMA.md section 2) and go out
with the next `publish.sh`. The audit writes `unarchive` rows itself; every other event is a
human or `kb-maintain` decision.

## Correcting a fact

Fact files are never edited. To correct one:

1. Write a **new** fact under `facts/<scope>/<new-id>.md` with the corrected `claim`, `index_line`
   and body, and `supersedes: <old-id>` in its frontmatter.
2. Leave the old file untouched. The `supersedes` pointer alone archives it: `reindex.py` drops
   it from every shard and lists it in `index/ARCHIVE.md`.
3. `bash bin/publish.sh`. Check `index/ARCHIVE.md` afterwards: the old id must be listed there.
   A misspelt `supersedes` archives nothing and leaves both facts active.

Two in-place edits are allowed because they change routing, not content: the `skills:` list
(with a `refile` row in `lifecycle.jsonl`) and the `verify:` command (with a `reverify` row).
`publish.sh` refuses either without its row.

## Team mode

`confirmed` (a fact read in two distinct runs) is derived at audit time. With one author it means
"two of my runs". Once two or more people run the workflows, set `KB_TEAM_MODE=1` in
`~/.claude.env` and `confirmed` requires hits from **two distinct authors**; `pending.md` then
says so in its footer. The run clock, archive proposals and everything else are unchanged.

## Remote and credentials

The remote is any git host over HTTPS, normally `https://github.com/<owner>/ai-qa-agents-kb.git`.
Clone it into a folder named `ai-qa-agents-kb`.

Pushes use one token in `KB_GIT_TOKEN`: a GitHub fine-grained personal access token (Contents:
read and write) or a GitLab project token. Put it in `~/.claude.env`:

```sh
export KB_GIT_TOKEN=...
```

`publish.sh` and `sync.sh` read that variable (falling back to that one line of `~/.claude.env`,
or of the file named by `KB_ENV_FILE`, when the shell was started before the token existed) and
hand it to git through a one-shot credential helper (`bin/git-remote-env.sh`). It never lands in
git config, a remote URL, or a process argument list. Over HTTPS the token is the **only**
credential the scripts use: they disable terminal prompts, the editor's askpass program and the
keychain helper, because inside the agent sandbox those either fail slowly or block behind a
dialog nobody can see. Without the token a publish prints `NOT_PUSHED` fast and keeps the commit
local. SSH remotes are unaffected.

On GitLab, the token's user must be allowed to push commits authored by other people: commit
authorship is real (`publish.sh` commits as `git config user.email`, and every row carries
`author`).

CI is GitHub Actions (`.github/workflows/kb-check.yml`); it runs the lint and the tests on every
push and pull request.

**Never commit here with raw git** to facts or rows. The only exception is maintenance of
`bin/`, `tests/` and the top-level docs.

## Layout

```
facts/workflow/<id>.md   how the workflow itself goes wrong    write-once
facts/codebase/<id>.md   how the app's code behaves             write-once
ledger.jsonl             what capture-learnings did            append-only
lifecycle.jsonl          archive/promote/supersede decisions   append-only
stats/<author>.jsonl     which facts were actually read        append-only, one per author
index/                   generated by bin/reindex.py           gitignored
promotions/pending.md    generated by bin/audit.py             gitignored
bin/                     reindex, lint, publish, sync, audit
.github/workflows/       CI (kb-check.yml)
tests/                   the tests for all of the above
```

## Tests

`pytest` is not required — everything is stdlib `unittest`:

```sh
python3 -m unittest discover -s tests          # from the repo root
.venv/bin/pytest tests -q                      # if you have pytest
```
