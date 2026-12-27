# Research notes for the dossier (design)

## Why

Wikipedia is not enough to judge a song or an album: Italian pages of one sentence (*E ti vengo a cercare*,
*Preghiera in gennaio*), English pages about the recording, not the words. The judgment needs what the
lyrics say and what Christian writers have said about the work. The author chose the mix (2026-12-26):
commentaries come automatically where the pipeline already reads them, and Claude researches by hand the
works where the research can change the outcome.

## Goals

- A research file per work, read by stage 4 like the press notes: a summary of the lyrics with a few short
  quoted lines, and Christian commentaries, each with its link.
- A list of the works worth researching, so that hand research goes where it changes the outcome.
- First use: the music benchmark, then measured by a calibration run.

## Non-goals

- No full lyrics stored anywhere, and none on a wiki: the files hold Claude's own summary, at most four
  quoted lines of at most 25 words each, and a link to the full text.
- No new paid search service in this change. The automatic part is the Catholic press feed, which already
  adds its notes to the dossier (`press_notes`). An automatic web search can come later, with its own key.
- Not only for music: the file format and the list command work in every domain, but only music is
  researched now.

## Approaches

1. Claude researches each work by hand: best quality, a few dozen works per session.
2. The pipeline searches the web automatically: covers every candidate, needs a paid search key, and lyrics
   sites block automated readers.
3. **The mix (chosen):** the press feed automatically, plus hand research of the works whose dossier is
   thin or whose scores are near the line.

## Design

- **Files:** `data/research/<QID>.json` (`data/` is not in git). Fields: `qid`, `researched` (date), `lyrics`
  (`summary`, `lines` (quoted lines), `url`, `lang`), `commentaries` (each `source` (author or outlet,
  date), `title`, `url`, `lang`, `summary`, `quote` (optional), `stance` (`positive`, `critical`, `mixed`)).
  Loading checks the copyright limits (at most 4 lines, at most 25 words per line or quote) and refuses a
  file that exceeds them.
- **Stage 4:** in the same wrapper that adds the press notes, research notes are added before the press
  notes and before the Wikipedia notes. They are headed "Lyrics (summary)" and "Commentary: <source>", with
  `label` (shown next to the evidence link, like a press note's). Like press notes, they turn an empty
  dossier into one.
- **`python -m pipeline research todo`** (with `--domain`): rows that have a dossier and no research file,
  where the work's own notes are under 2,000 characters, or stage 5 is near the line (best theme 0.35–0.50
  with no direct pass, or direct 0.60–0.80). With `--calibration`: the benchmark rows instead, all of them.
- **`python -m pipeline research check`**: validates every file, so a mistake shows before a run.
- **After research:** `redo 4 --qid Q…` for each researched work, then the stages run again.

## Left to the builder

The exact thresholds' constant names; how the notes are sorted within the research block; the CLI's
output layout.
