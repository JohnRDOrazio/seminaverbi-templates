# Research notes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stage 4 reads hand-written research files (a lyrics summary and Christian commentaries) for a work, and a command lists the works worth researching.

**Architecture:** A new module `pipeline/research.py` loads, validates and turns `data/research/<QID>.json` into dossier notes. The dossier wrapper in `pipeline/__main__.py`, which already adds press notes, adds them too. A `research` command lists the works to research (`todo`) and validates the files (`check`).

**Tech Stack:** Python 3, pytest, the existing pipeline package.

**Spec:** `docs/superpowers/specs/2026-12-26-research-notes-design.md`

## Global Constraints

- Files live in `<directory of --db>/research/<QID>.json` (by default `data/research/`, outside git).
- At most 4 quoted lyric lines; at most 25 words per line and per commentary quote. A file over either limit is refused, never truncated.
- `stance` is one of `positive`, `critical`, `mixed`.
- Note order in the dossier: press notes, then research notes, then the domain's own notes.
- Research notes, like press notes, turn an "empty dossier" drop into a pass.
- Never store full lyrics: the summary is Claude's own words.

## Review Focus

- A malformed JSON file: stage 4 must not crash the run; the row's dossier goes on without research and `research check` names the file.
- A file whose `qid` differs from its file name: refused (a misnamed file must not attach to another work).
- A research file for a row with press notes too: both kept, press first, languages recounted once.
- `research todo` on a row whose stage 5 is missing (stage 4 done, 5 not yet): judged on dossier length only.
- A commentary with no `quote`: valid; its note text is the summary alone.

---

### Task 1: The research module

**Files:**
- Create: `pipeline/research.py`
- Test: `tests/test_pipeline_research.py`

**Interfaces:**
- Produces:
  - `MAX_LINES = 4`, `MAX_WORDS = 25`, `STANCES = ("positive", "critical", "mixed")`
  - `research_dir(db: str | Path) -> Path` (the db's directory / "research")
  - `problems(data: dict, qid: str) -> list[str]` (empty when valid)
  - `load(directory: Path, qid: str) -> dict | None` (None when no file; raises `ResearchError` (ValueError) naming the file when it is unreadable or `problems` is not empty)
  - `notes(data: dict) -> list[dict]`: the lyrics note `{"lang", "url", "heading": "Lyrics (summary)", "label": "Lyrics (summary)", "text": summary + the quoted lines, each on its own paragraph in quotation marks, "about": "research"}`, then one note per commentary `{"lang", "url", "heading": "Commentary: <source>", "label": "<source>: <title>", "text": summary (+ "\n\n“quote”"), "stance", "about": "research"}`.

- [ ] **Step 1: Write the failing tests**: `test_a_valid_file_becomes_a_lyrics_note_and_one_note_per_commentary`; `test_more_than_four_lines_is_refused`; `test_a_line_or_quote_over_25_words_is_refused`; `test_an_unknown_stance_is_refused`; `test_a_file_for_another_qid_is_refused`; `test_no_file_is_none`; `test_malformed_json_raises_research_error_naming_the_file`; `test_a_commentary_without_a_quote_is_its_summary`; `test_lyrics_are_optional_and_commentaries_too_but_not_both`.
- [ ] **Step 2:** `.venv/bin/python -m pytest tests/test_pipeline_research.py -q`: fails (no module).
- [ ] **Step 3:** Implement the interfaces above.
- [ ] **Step 4:** The tests pass.
- [ ] **Step 5:** Commit.

### Task 2: Research notes in the dossier

**Files:**
- Modify: `pipeline/__main__.py` (the `dossier` closure in `_stage_functions`)
- Test: `tests/test_pipeline_cli.py`

**Interfaces:**
- Consumes: `research.research_dir`, `research.load`, `research.notes`, `research.ResearchError`.
- The closure needs the db path: `_stage_functions(domain, queue, cfg)` reads it from `queue.path` if the Queue keeps one, else gains a `research: Path | None` argument filled from `args.db` by its callers.

- [ ] **Step 1: Write the failing tests**: `test_research_notes_come_after_press_and_before_the_domain_notes`; `test_research_notes_save_an_empty_dossier`; `test_a_broken_research_file_leaves_the_dossier_without_research_and_says_so` (stderr names the file, outcome as without research); `test_languages_are_counted_over_the_merged_notes`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Merge press and research notes in one path: extra = press notes + research notes; if empty, return as now; an "empty dossier" drop becomes a pass; any other drop is kept; languages recounted.
- [ ] **Step 4:** The tests pass, and the whole suite.
- [ ] **Step 5:** Commit.

### Task 3: The `research` command

**Files:**
- Modify: `pipeline/__main__.py` (parser, `cmd_research`, `COMMANDS`), `pipeline/research.py`
- Test: `tests/test_pipeline_research.py`, `tests/test_pipeline_cli.py`

**Interfaces:**
- Produces in `research.py`: `THIN_CHARS = 2000`, `NEAR_THEME = (0.35, 0.50)`, `NEAR_DIRECT = (0.60, 0.80)`; `todo(queue, domain: str, directory: Path, calibration: bool = False) -> list[tuple[Row, str]]` (row and reason: `thin dossier (N chars)`, `best theme 0.42`, `direct 0.68`, or `benchmark`).
- CLI: `python -m pipeline research todo [--calibration]` prints `QID  name  reason`, one per line, then `research todo: N works`; `python -m pipeline research check` prints each refused file with its problem and returns 1 if any, else `research check: N files valid`.
- The work's own notes, for THIN_CHARS: not `Wikidata`, not `about` in (`text`, `research`), no `label` (press).

- [ ] **Step 1: Write the failing tests**: `test_todo_lists_a_thin_dossier`; `test_todo_lists_a_best_theme_near_the_line_without_direct_pass`; `test_todo_lists_a_direct_connection_near_the_line`; `test_todo_skips_a_researched_work_and_clear_cases`; `test_todo_without_stage_5_uses_the_dossier_length_only`; `test_todo_calibration_lists_every_benchmark_row_without_a_file`; `test_check_returns_1_and_names_a_bad_file`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** The tests pass, and the whole suite.
- [ ] **Step 5:** README: a "Research notes" paragraph (file format, limits, `research todo|check`, `redo 4 --qid` after research). Commit.
