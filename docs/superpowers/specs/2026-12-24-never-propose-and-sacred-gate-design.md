# Never-propose list and sacred gate (short design)

Approved by the author on 2026-12-24.

## Why
Art calibration showed that *Piss Christ* (a benchmark control) would become a proposal: Jev read its connection
as direct (0.66), not as shock, and a shock connection with a theme passes anyway. The author's ruling:
**no proposal may be scandalous or desecrating, not even as a discernment article.** Nothing in the pipeline
enforced that.

## Goals
- A work on a never-propose list is never proposed, whatever source brings it in (Wikidata queries, the curated
  lists, the Catholic press, a benchmark release).
- In every domain, stage 5 asks Jev whether the work mocks, desecrates or degrades what Christians hold sacred,
  or is known chiefly for scandal. At 0.50 or above a new row is dropped. From 0.25 up to 0.50 it is held: never
  published, listed for the author.
- Proposals already open get the same question. Those at 0.25 or above are listed for the author and their pages
  are no longer rewritten. Nothing is withdrawn automatically.
- In the same PR: the art seed list (`art.works`); curated-list works skip the quick check (Velázquez's *Christ
  Crucified* was dropped there at 0.16 while its connection is 0.99); the calibration report shows only the
  domain asked for.

## Non-goals and anti-goals
- No change to the connection types or the theme thresholds.
- Works that show suffering, violence or sin faithfully (the Isenheim Altarpiece, Dalí's Christ, *The Passion of
  the Christ*), or criticise the Church, must not be caught by that alone. Catching them would be a failure.

## Approaches
1. **Chosen:** a config list plus one Jev question in every domain. The list is certain for known works; the
   question catches the next one.
2. Art only, leaning on the `entertainment` connection: rejected. Jev missed exactly this case, and films,
   books and songs can be scandalous too.
3. A list only: rejected. It protects only the works someone already thought of.

## Decided
- `config/pipeline.json` top level: `"never_propose": [{"qid", "name", "reason"}]`, starting with *Piss Christ*
  (Q2417715).
- The list is applied at triage for every domain (live rows; calibration rows still pass so they stay
  measurable), again at publish, and `release-benchmark` refuses a listed QID.
- Thresholds: drop at 0.50, hold from 0.25. They are checked on the art benchmark: *Piss Christ* must reach the
  drop; the 18 strong and implicit works must stay under the hold.
- Curated-list skip is by QID: a row whose QID is in its domain's `works` skips stage 3 (recorded as such). A
  rule on "depicts Jesus" was considered and dropped: it would wave through every generic devotional image the
  quick check exists to filter. Velázquez's *Christ Crucified* goes on the art list.

## Left to the builder
The question's wording (verbatim, since answers are cached by its hash), the name of the recheck command, the
report's layout for the new score.
