# Runbook

Tested on Python 3.13. State lives in the SQLite file you pass to `Store(path)`; the default
API uses an in-memory store, so **a restart loses everything** (see below).

## Start and stop
```bash
make install
REVIEWER_TOKEN=<long random value> make serve      # http://localhost:8000
```
Stop with Ctrl-C. With no `REVIEWER_TOKEN`, the review endpoints return 403 by design.

## Health
`GET /health` returns `{"status":"ok","awaiting_human":N}`. A growing `awaiting_human` means
reviewers are behind. Every escalation counts here, and it has already paged its team.

## Reviewing
```bash
curl -H "X-Reviewer-Token: $T" localhost:8000/review                       # what is waiting
curl -H "X-Reviewer-Token: $T" -H "X-Reviewer: dana" -X POST \
     -d '{"edits": {"draft": "Hello, ..."}}' -H 'content-type: application/json' \
     localhost:8000/review/<id>/approve                                     # approve, optionally edited
curl -H "X-Reviewer-Token: $T" -X POST -d '{"note": "wrong answer"}' \
     -H 'content-type: application/json' localhost:8000/review/<id>/reject
```
Editable fields: `route`, `team`, `draft`, `priority`. A second approval returns 409. An invalid
edit returns 422 and changes nothing.

## Changing the rules
| Change | Where |
|---|---|
| Add a Severity 1 phrase | `SEV1_PATTERNS` in `intake_workflow/policy.py` |
| Add a sensitive HR phrase | `HR_SENSITIVE_PATTERNS` |
| Change which team owns a category | `CATEGORY_TEAM` |
| Change required details | `REQUIRED_FIELDS` |
| Confidence thresholds | `LOW_CONFIDENCE`, `FAQ_CONFIDENCE` |

After **any** rule change: add a case to `evals/cases.py`, then run `make test && make eval`.

## A real incident was handled badly
1. Find the run: `GET /requests/<id>`. Its `history` lists each step, and `rule` says which rule decided.
2. If `rule` is not `SEV1`, the text matched no pattern. This is the known weak point (README, E12).
   Add the phrase to `SEV1_PATTERNS`, add the exact text as a new golden case, re-run.
3. If the rule was `SEV1` but nobody reacted, check the `it_security` queue entry exists
   (`queue` in the response). The page is a queue entry in this demo; a real deployment needs
   an on-call paging integration.

## Before every deploy
```bash
make test && make eval      # both must exit 0
```
`make eval` exits 1 on any missed escalation (under the real or any sabotaged extractor) or any
failing case not marked `known_gap`.

## Known failure modes
| Symptom | Cause | What to do |
|---|---|---|
| Everything pending vanished after restart | Default API store is in memory | Build the app with `Engine(Store("intake.db"))` |
| Requests flood the review queue | Extractor unsure, or it is down | Check `rule` on pending runs: many `LOW_CONFIDENCE` or `EXTRACTION_FAILED` means the model step is unhealthy |
| A reply was approved but not sent | Execution is not transactional with the state change | Check `history` for `sent_draft`; re-send by hand |
| Employee wrote in another language | Mock extractor reads English only | Falls to `LOW_CONFIDENCE`, so a person reads it |
