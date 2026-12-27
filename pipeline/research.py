"""Research notes: what a work's lyrics say and what Christian writers have said about it, researched by hand.

One file per work, `<directory of the db>/research/<QID>.json` (`data/research/` by default, outside git):

    {"qid": "Q…", "researched": "YYYY-MM-DD",
     "lyrics": {"summary": "…", "lines": ["…"], "url": "…", "lang": "it"},
     "commentaries": [{"source": "<author or outlet> (<date>)", "title": "…", "url": "…", "lang": "en",
                       "summary": "…", "quote": "…", "stance": "positive" | "critical" | "mixed"}]}

The summary is the researcher's own words, never the lyrics: at most MAX_LINES lines are quoted, of at most
MAX_WORDS words each, and a commentary's quote is as short. A file over either limit is refused, not cut.
Stage 4 puts the notes first in the dossier, before the press notes (see pipeline.__main__), and a file whose
rendered notes pass MAX_BLOCK characters is refused, so the research always lands whole in the first part."""

import json
from pathlib import Path

MAX_LINES = 4
MAX_WORDS = 25
MAX_SUMMARY = 1500  # characters per summary
MAX_BLOCK = 16_000  # characters of the rendered research notes: they fit whole in the dossier's first part
MAX_COMMENTARIES = 8
STANCES = ("positive", "critical", "mixed")
LYRICS = "Lyrics (summary)"


class ResearchError(ValueError):
    """A research file that cannot be read or breaks the limits; the message names the file."""


def research_dir(db) -> Path:
    return Path(db).parent / "research"


def _words(text: str) -> int:
    return len(str(text).split())


def _blank(value) -> bool:
    return not isinstance(value, str) or not value.strip()


def problems(data: dict, qid: str) -> list[str]:
    """What is wrong with a research file's content, empty when it is valid."""
    if not isinstance(data, dict):
        return ["not a JSON object"]
    out = []
    if data.get("qid") != qid:
        out.append(f"qid is {data.get('qid')!r}, not {qid}")
    lyrics, commentaries = data.get("lyrics"), data.get("commentaries", [])
    if "lyrics" in data and not isinstance(lyrics, dict):
        out.append("lyrics: not an object")
        lyrics = None
    if not isinstance(commentaries, list):
        out.append("commentaries: not a list")
        commentaries = []
    if not lyrics and not commentaries and not out:
        out.append("neither lyrics nor commentaries")
    if len(commentaries) > MAX_COMMENTARIES:
        out.append(f"{len(commentaries)} commentaries, at most {MAX_COMMENTARIES}")
    if lyrics is not None:
        for key in ("summary", "url", "lang"):
            if _blank(lyrics.get(key)):
                out.append(f"lyrics: no {key}")
        if isinstance(lyrics.get("summary"), str) and len(lyrics["summary"]) > MAX_SUMMARY:
            out.append(f"lyrics: summary over {MAX_SUMMARY} characters")
        lines = lyrics.get("lines", [])
        if not isinstance(lines, list) or any(_blank(line) for line in lines):
            out.append("lyrics: lines must be a list of quoted lines")
        else:
            if len(lines) > MAX_LINES:
                out.append(f"lyrics: {len(lines)} lines quoted, at most {MAX_LINES}")
            out += [f"lyrics: line {i} over {MAX_WORDS} words" for i, line in enumerate(lines, 1)
                    if _words(line) > MAX_WORDS]
    for i, c in enumerate(commentaries, 1):
        if not isinstance(c, dict):
            out.append(f"commentary {i}: not an object")
            continue
        for key in ("source", "title", "url", "lang", "summary"):
            if _blank(c.get(key)):
                out.append(f"commentary {i}: no {key}")
        if c.get("stance") not in STANCES:
            out.append(f"commentary {i}: stance {c.get('stance')!r}, not one of {', '.join(STANCES)}")
        if isinstance(c.get("summary"), str) and len(c["summary"]) > MAX_SUMMARY:
            out.append(f"commentary {i}: summary over {MAX_SUMMARY} characters")
        quote = c.get("quote")
        if quote is not None and not isinstance(quote, str):
            out.append(f"commentary {i}: quote must be text")
        elif quote and _words(quote) > MAX_WORDS:
            out.append(f"commentary {i}: quote over {MAX_WORDS} words")
    if not out:
        from pipeline.stages import _note_text
        size = len("\n\n".join(_note_text(n) for n in notes(data)))
        if size > MAX_BLOCK:
            out.append(f"research block over {MAX_BLOCK} characters ({size})")
    return out


def load(directory: Path, qid: str) -> dict | None:
    """The work's research, None when it has no file; ResearchError when the file is unreadable or invalid."""
    path = Path(directory) / f"{qid}.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ResearchError(f"{path}: {exc}") from exc
    if found := problems(data, qid):
        raise ResearchError(f"{path}: {'; '.join(found)}")
    return data


def _quoted(text: str) -> str:
    return f"“{' '.join(text.split())}”"


def notes(data: dict) -> list[dict]:
    """Dossier notes: the lyrics summary with its quoted lines, then one note per commentary."""
    out = []
    if lyrics := data.get("lyrics"):
        text = "\n\n".join([lyrics["summary"].strip(), *(_quoted(l) for l in lyrics.get("lines") or [])])
        out.append({"lang": lyrics["lang"], "url": lyrics["url"], "heading": LYRICS, "label": LYRICS,
                    "about": "research", "text": text})
    for c in data.get("commentaries") or []:
        text = c["summary"].strip() + (f"\n\n{_quoted(c['quote'])}" if c.get("quote") else "")
        note = {"lang": c["lang"], "url": c["url"], "heading": f"Commentary: {c['source']}",
                "label": f"{c['source']}: {c['title']}", "about": "research", "stance": c["stance"], "text": text}
        if c["stance"] == "critical":  # read by the judge, never cited as a theme's support (as the press)
            note["evidence"] = False
        out.append(note)
    return out


# ---- which works to research ----

THIN_CHARS = 2000  # a dossier whose own notes are shorter than this is worth researching
NEAR_THEME = (0.35, 0.50)  # best theme in this range, no direct pass: near the line
NEAR_DIRECT = (0.60, 0.80)  # direct connection in this range, no kept theme: near the line


def _own_chars(notes: list[dict]) -> int:
    """Characters of the notes about the work itself: not the Wikidata facts, a set text, the press or research."""
    return sum(len(n.get("text", "")) for n in notes
               if n.get("heading") != "Wikidata" and n.get("about") not in ("text", "research") and not n.get("label"))


def _why(row) -> str | None:
    chars = _own_chars((row.data.get(4) or {}).get("notes", []))
    if chars < THIN_CHARS:
        return f"thin dossier ({chars} chars)"
    result = row.data.get(5)
    if not result or result.get("themes") and any(t["p"] >= NEAR_THEME[1] for t in result["themes"]):
        return None
    connection = result.get("connection") or {}
    direct = connection.get("probabilities", {}).get("direct", 0) if connection.get("choice") == "direct" else 0
    best = max((result.get("theme_scores") or {}).values(), default=0)
    if NEAR_THEME[0] <= best < NEAR_THEME[1] and direct < NEAR_DIRECT[1]:
        return f"best theme {best:.2f}"
    if NEAR_DIRECT[0] <= direct < NEAR_DIRECT[1]:
        return f"direct {direct:.2f}"
    return None


def todo(queue, domain: str, directory: Path, calibration: bool = False) -> list[tuple]:
    """(row, reason) for each row of `domain` with a dossier and no research file, worth researching: live rows
    whose own notes are under THIN_CHARS or whose stage 5 is near the line; with `calibration`, every benchmark
    row instead (reason "benchmark")."""
    out = []
    rows = queue.calibration_rows() if calibration else queue._rows("calibration=0", ())
    for row in sorted(rows, key=lambda r: r.qid):
        skipped = any(row.outcomes.get(stage) == "drop" and data.get("skipped") is True  # the author's skip
                      for stage, data in row.data.items())
        if row.domain != domain or 4 not in row.data or skipped or row.status == "declined":
            continue
        if (Path(directory) / f"{row.qid}.json").is_file():
            continue
        why = "benchmark" if calibration else _why(row)
        if why:
            out.append((row, why))
    return out


def check(directory: Path) -> tuple[int, list[str]]:
    """(valid files, problems) over every research file."""
    good, bad = 0, []
    for path in sorted(Path(directory).glob("*.json")) if Path(directory).is_dir() else []:
        try:
            notes(load(directory, path.stem))
            good += 1
        except Exception as exc:  # noqa: BLE001 - any broken file is reported, never raised
            bad.append(str(exc) if isinstance(exc, ResearchError) else f"{path}: {exc!r}")
    return good, bad
