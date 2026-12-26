"""Research notes: what a work's lyrics say and what Christian writers have said about it, researched by hand.

One file per work, `<directory of the db>/research/<QID>.json` (`data/research/` by default, outside git):

    {"qid": "Q…", "researched": "YYYY-MM-DD",
     "lyrics": {"summary": "…", "lines": ["…"], "url": "…", "lang": "it"},
     "commentaries": [{"source": "<author or outlet> (<date>)", "title": "…", "url": "…", "lang": "en",
                       "summary": "…", "quote": "…", "stance": "positive" | "critical" | "mixed"}]}

The summary is the researcher's own words, never the lyrics: at most MAX_LINES lines are quoted, of at most
MAX_WORDS words each, and a commentary's quote is as short. A file over either limit is refused, not cut.
Stage 4 adds the notes to the dossier after the press notes (see pipeline.__main__)."""

import json
from pathlib import Path

MAX_LINES = 4
MAX_WORDS = 25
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
    lyrics, commentaries = data.get("lyrics"), data.get("commentaries") or []
    if not lyrics and not commentaries:
        out.append("neither lyrics nor commentaries")
    if lyrics:
        for key in ("summary", "url", "lang"):
            if _blank(lyrics.get(key)):
                out.append(f"lyrics: no {key}")
        lines = lyrics.get("lines") or []
        if len(lines) > MAX_LINES:
            out.append(f"lyrics: {len(lines)} lines quoted, at most {MAX_LINES}")
        out += [f"lyrics: line {i} over {MAX_WORDS} words" for i, line in enumerate(lines, 1)
                if _words(line) > MAX_WORDS]
    if not isinstance(commentaries, list):
        return out + ["commentaries: not a list"]
    for i, c in enumerate(commentaries, 1):
        for key in ("source", "title", "url", "lang", "summary"):
            if _blank(c.get(key)):
                out.append(f"commentary {i}: no {key}")
        if c.get("stance") not in STANCES:
            out.append(f"commentary {i}: stance {c.get('stance')!r}, not one of {', '.join(STANCES)}")
        if c.get("quote") and _words(c["quote"]) > MAX_WORDS:
            out.append(f"commentary {i}: quote over {MAX_WORDS} words")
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
        out.append({"lang": c["lang"], "url": c["url"], "heading": f"Commentary: {c['source']}",
                    "label": f"{c['source']}: {c['title']}", "about": "research", "stance": c["stance"],
                    "text": text})
    return out
