# Never-propose list and sacred gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** No scandalous or desecrating work is ever proposed; art gets its seed list and two small fixes.

**Architecture:** A `never_propose` list in `config/pipeline.json`, read by a small `pipeline/guard.py` and applied at
triage, publish and benchmark release. One shared Jev question (`Judge.sacred`) asked at stage 5 in every domain,
whose score drops or holds a row; a `screen` command asks it of rows already past stage 5.

**Tech Stack:** Python 3.12, pytest, TypeSafe System One (Jev) through `pipeline.judge`, SQLite queue.

**Spec:** `docs/superpowers/specs/2026-12-24-never-propose-and-sacred-gate-design.md`

## Global Constraints
- `SACRED_DROP = 0.50`, `SACRED_HOLD = 0.25` (in `pipeline/stages.py`).
- First list entry: `{"qid": "Q2417715", "name": "Piss Christ (Andres Serrano)", "reason": "desecrating: the author's ruling of 2026-12-24"}`.
- Calibration rows are never dropped by the list or the gate: their scores are recorded and reported.
- Nothing already open is withdrawn or edited on the wiki by this change.

## Review Focus
- A listed QID arriving through the press (no domain `candidates` run): must still be dropped at triage. Test in Task 1.
- An open proposal that scores ≥ 0.25 on `screen`: publish must leave its page alone, and the ranking must still list it. Test in Task 3.
- A row from before this change, with a stage-5 result and no `sacred` score: publish must treat it as not held (it is screened, not guessed). Test in Task 3.
- `release-benchmark Q2417715`: refused with a message, exit 1. Test in Task 1.
- Jev failing on the sacred question: the stage raises and the row stays pending, as for the other questions (existing `run_stage` behaviour). No new test.

---

### Task 1: Never-propose list

**Files:** Create `pipeline/guard.py`; modify `pipeline/__main__.py` (`_triage_stage`, `cmd_release_benchmark`),
`pipeline/publish.py` (`publish`), `config/pipeline.json`; test `tests/test_pipeline_guard.py`.

**Interfaces:** Produces `guard.never_propose(cfg: dict) -> dict[str, dict]` (QID → entry) and
`guard.excluded(qid: str, cfg: dict) -> str | None` (the reason, or None).

- [ ] Tests: `test_listed_live_row_is_dropped_at_triage_in_every_domain` (parametrized over the five domains;
  reason starts `never propose:`), `test_listed_calibration_row_still_passes_triage`,
  `test_publish_skips_a_listed_row`, `test_release_benchmark_refuses_a_listed_qid` (exit 1, row unchanged),
  `test_config_lists_piss_christ`.
- [ ] Run them: FAIL. Implement. Run the whole suite: PASS. Commit `feat(pipeline): a never-propose list`.

### Task 2: The sacred question at stage 5

**Files:** modify `pipeline/judge.py` (`SACRED` wording, `Judge.sacred(row, text) -> float`, a Noul like
`plausible`), `pipeline/stages.py` (`adjudicate`); test `tests/test_pipeline_stages.py`.

**Interfaces:** `adjudicate` result gains `"sacred": float` and `"held": bool`.

- [ ] Tests (fake judge returning a set score): `test_sacred_at_drop_threshold_drops_a_live_row` (0.50 → drop),
  `test_sacred_between_thresholds_passes_held` (0.30 → pass, held True), `test_sacred_below_hold_is_not_held`
  (0.24), `test_calibration_row_keeps_its_sacred_score_and_passes` (0.9 → pass).
- [ ] Run: FAIL. Implement (asked once, of the first part, like `connection`). Suite: PASS. Commit.

### Task 3: Publish holds, and `screen` for rows already past stage 5

**Files:** modify `pipeline/publish.py`, `pipeline/__main__.py` (new `screen [--domain]`), `pipeline/queue.py` if a
data update helper is needed; test `tests/test_pipeline_publish.py`, `tests/test_pipeline_cli.py`.

**Interfaces:** `screen` asks `Judge.sacred` of each stage-5 `pass` row without a `sacred` score, stores
`sacred`/`held` (`held` when ≥ SACRED_HOLD; an open row is never dropped), and prints one line per row at
SACRED_HOLD or above: QID, name, score, status, page.

- [ ] Tests: `test_publish_skips_held_rows_but_ranking_lists_open_ones`, `test_unscreened_row_is_published`,
  `test_screen_scores_only_unscored_rows_and_lists_the_held` (fake judge).
- [ ] Run: FAIL. Implement. Suite: PASS. Commit.

### Task 4: Art fixes and seed list

**Files:** modify `pipeline/stages.py` (`quick`), `pipeline/calibration.py` (`report(..., domain=None)`, the
`sacred` line and verdicts "would be dropped: desecrating 0.xx" / "would be held for the author 0.xx"),
`pipeline/__main__.py` (`cmd_calibrate` passes the domain), `config/pipeline.json` (`art.works`, each QID checked
on Wikidata: label, sitelinks, P31 a work class), README (the list, the gate, `screen`).

- [ ] Tests: `test_curated_work_skips_the_quick_check` (no Jev call; data `{"skipped": "curated list"}`),
  `test_report_shows_only_the_domain_asked`, `test_report_shows_the_sacred_verdicts`.
- [ ] Run: FAIL. Implement. Suite: PASS. Commit.

### Task 5: Check on real data
- [ ] `calibrate --domain art`: *Piss Christ* ≥ 0.50; the 18 strong and implicit works < 0.25; Velázquez passes.
  If not, bring the scores to the author before changing a threshold.
- [ ] `screen` on film and literature; list the held rows for the author.
- [ ] PR, CodeRabbit, merge only with the author's go-ahead.
