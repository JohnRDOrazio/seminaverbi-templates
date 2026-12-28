"""Music: the owned classes, Jev's wording and triage (stage 2).

Sources, tagged on each queue row: ``form`` (sacred forms), ``genre``, ``facet`` (subjects), ``artist`` (works of
the configured artists) and ``calibration``. Stage-0 data on a row: ``count`` (sitelinks), ``instance_of`` (P31
QIDs), ``folded_into`` (the composition QID a part was folded into) and ``anthem`` (P31 has an anthem class).
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from pathlib import Path

from pipeline import load_config
from sync import categories
from sync.wikidata import WikidataClient

from . import benchmark as benchmark_code
from . import common, film

# Musical work/composition, song, album, hymn, and the single (a release; Q134556, checked on Wikidata).
WORK_CLASSES: tuple[str, ...] = ("Q105543609", "Q7366", "Q482994", "Q484692", "Q134556")
FOLD_WHOLES = ("Q105543609",)  # a part folds only into a composition...
FOLD_STOP = ("Q482994",)  # ...never into an album: a song stays a song

PERSON = "Q5"
GROUPS = {"Q215380", "Q2088357"}  # musical group, musical ensemble
RECORDINGS = {"Q3302947", "Q106805967", "Q6942562"}  # audio recording, performed music, musical performance

# Jev's wording for the quick judgment, the connection choice and its options (pipeline.judge asks with these).
# Verbatim: the cached answers are keyed by a hash of this text.
QUESTIONS = {
    "plausible": ("Does the musical work described in `text` plausibly show the influence of the Gospel, or a seed "
                  "of the Word (a moral or spiritual truth that the Gospel brings to fulfilment)? The work need not "
                  "be religious: an implicit seed in one song, verse or movement is enough."),
    "connection": ("`text` is a dossier on one musical work (a song, an album, or a composition with its "
                   "movements). How does the work relate to the Gospel? A work need not be religious to carry seeds "
                   "of the Word: a moral or spiritual truth that the Gospel brings to fulfilment (mercy, "
                   "forgiveness, sacrifice, conversion, hope...) is enough, even when it is implicit and found in a "
                   "single song, verse or movement. Judge the work, its words and its setting, not the artist's "
                   "reputation."),
    "connections": {
        "direct": "direct Christian or biblical influence",
        "seeds": "implicit seeds of the Word: a truth the Gospel fulfils, in the whole work or in one song, "
                 "verse or movement",
        "entertainment": "biblical or Christian imagery used for entertainment",
        "none": "no connection, not even an implicit one",
    },
}

covered = common.covered_with_parts  # stage 1 applies the parts rule


def press_stage0(qid: str, entity: dict, sparql) -> dict:
    """Stage-0 data for a whole the press found: its parts, so coverage through a part routes it to enrichment."""
    return common.press_parts(qid, entity, sparql, "music", FOLD_WHOLES, FOLD_STOP)


def owns(instance_of: Iterable[str], sparql, cache: Path | None = None) -> bool:
    """True when a P31 QID is one of the music classes or a subclass of one (the Catholic media hook)."""
    return common.owns(instance_of, WORK_CLASSES, sparql, cache)


def triage(row, cfg: dict) -> tuple[str, str]:
    """Stage 2: ('drop', reason) for a person or group, a recording or edition, a part folded into its whole, an
    anthem not on the curated list (stage-0 `anthem`, set by `before_triage`), or a row under the sitelink floor
    (the artist floor when the artist is the only source; none for a kept press mention or a curated `list` work).
    Calibration always passes."""
    if row.calibration:
        return "pass", "calibration"
    data = row.data.get(0, {})
    classes = set(data.get("instance_of", []))
    if PERSON in classes:
        return "drop", "a person, not a work"
    is_work = bool(classes & set(WORK_CLASSES))  # a song also tagged as a recording or group stays a work
    if not is_work and classes & GROUPS:
        return "drop", "a person, not a work"
    if not is_work and classes & RECORDINGS:
        return "drop", "a recording or edition, not a work of its own"
    if data.get("folded_into"):
        return "drop", f"folded into {data['folded_into']}"
    if data.get("anthem") and row.qid not in _listed_qids(cfg["music"]):
        return "drop", ANTHEM_REASON
    if common.press_exempt(row) or "list" in row.sources:  # a curated work needs no floor
        return "pass", ""
    # the artist floor is music's own key: domain_config lifts only the keys the top level has (the sitelink floor)
    artist_only = set(row.sources) == {"artist"}
    floor = cfg["music"]["artist_sitelink_floor"] if artist_only else cfg["sitelink_floor"]
    count = data.get("count", 0)
    if count < floor:
        return "drop", f"{count} sitelinks, under the floor of {floor}"
    return "pass", ""


def _skippable(row: dict) -> bool:
    """A person, or a group that is no work (a row of a work class is kept whatever else it is)."""
    classes = set(row.get("types", "").split())
    return PERSON in classes or (not classes & set(WORK_CLASSES) and bool(classes & GROUPS))


def _gather(sparql, pattern: str, label: str, floor: int) -> list[dict]:
    """The rows of `pattern` bounded to each work class (its closure, see common.bounded) with at least `floor`
    sitelinks, one row per item; people and groups are reported and left out."""
    found: dict[str, dict] = {}
    for cls in WORK_CLASSES:
        query = common.bounded(pattern, cls, common.class_closure(sparql, [cls]), floor)
        for row in common.run_query(sparql, "music", f"{label} ({cls})", query):
            if _skippable(row):
                print(f"music candidates: {row['item']} is a person or group, skipped")
            else:
                found.setdefault(row["item"], row)
    return list(found.values())


def _anthems(sparql, music: dict) -> set[str]:
    """The excluded classes (secular hymns: national and regional anthems) and their subclasses, except the kept
    ones (a coronation anthem, a freedom song) and theirs."""
    left_out = common.class_closure(sparql, music.get("excluded_forms", []))
    return left_out - common.class_closure(sparql, music.get("kept_forms", []))


def _forms(sparql, music: dict) -> set[str]:
    """The forms and their subclasses, less the anthem classes (`_anthems`). A work of an anthem class that another
    query finds still comes in, and triage drops it unless it is on the curated list (`before_triage`)."""
    return common.class_closure(sparql, music["forms"]) - _anthems(sparql, music)


ANTHEM_REASON = "a national or regional anthem (not a music form)"


def _listed_qids(music: dict) -> set[str]:
    return {w["qid"] for w in music.get("works", [])}


def before_triage(queue, sparql, cfg: dict) -> int:
    """Run by the command line right before stage 2 (after candidates and the press have added their rows)."""
    return mark_anthems(queue, _anthems(sparql, cfg["music"]), cfg["music"])


def mark_anthems(queue, anthems: set[str], music: dict) -> int:
    """Record on every open music row whether its P31 has an anthem class (stage-0 `anthem`), and send to triage
    again an unlisted anthem that stage 2 did not drop as one, and an anthem drop that is now on the curated list.
    An anthem drop of a row that is no longer an anthem class stays (a hand drop of an untyped anthem has the same
    reason); a row skipped by hand is never touched. Returns the rows reopened."""
    listed = _listed_qids(music)
    reopened = 0
    for row in queue.open_rows("music"):
        if row.skipped or 0 not in row.outcomes:
            continue
        data = row.data.get(0, {})
        anthem = bool(set(data.get("instance_of", [])) & anthems)
        if bool(data.get("anthem")) != anthem:
            queue.set_outcome(row.qid, 0, row.outcomes[0], {**data, "anthem": anthem})
        dropped_as_anthem = row.outcomes.get(2) == "drop" and row.data.get(2, {}).get("reason") == ANTHEM_REASON
        should_drop = anthem and row.qid not in listed
        if 2 in row.outcomes and ((should_drop and not dropped_as_anthem) or (dropped_as_anthem and row.qid in listed)):
            queue.redo(2, row.qid)
            reopened += 1
    return reopened


def candidates(queue, sparql, wikipedia, cfg: dict, wikidata=None, covered=None) -> int:
    """Stage 0: add the form, genre, facet and seed-artist candidates to the queue; returns the rows added.
    Parts fold into their composition (never a song into its album); `wikipedia` and `wikidata` are unused. The
    queries keep only works at the floor of their source (the artist floor for the artists), as triage does."""
    added = 0
    try:  # from the first query: a failed one still holds the benchmark works already queued
        music = cfg["music"]
        floors = {"artist": music["artist_sitelink_floor"]}
        patterns: list[tuple[str, str, str]] = []
        forms = common.values(sorted(_forms(sparql, music)))
        patterns.append(("form", "forms", f"  VALUES ?f {{ {forms} }}\n  ?item wdt:P7937|wdt:P136|wdt:P31 ?f ."))
        patterns.append(("genre", "genres",
                         f"  VALUES ?genre {{ {common.values(music['genres'])} }}\n  ?item wdt:P136 ?genre ."))
        patterns += [("facet", f"facet {d}", p) for d, p in common.facet_patterns(music) if d != "genres"]
        artists = [a["qid"] for a in music["artists"]]
        for i in range(0, len(artists), common.CHUNK):
            chunk = common.values(artists[i:i + common.CHUNK])
            patterns.append(("artist", f"artists {i // common.CHUNK + 1}",
                             f"  VALUES ?a {{ {chunk} }}\n  ?item wdt:P175|wdt:P86|wdt:P676 ?a ."))
        if covered is not None:
            common.recheck_pending(queue, "music", covered)
        for source, label, pattern in patterns:
            rows = _gather(sparql, pattern, label, floors.get(source, music["sitelink_floor"]))
            added += common.fold_parts(queue, sparql, rows, source, "music", FOLD_WHOLES, FOLD_STOP,
                                        recheck=covered)
        listed = benchmark_code.listed(sparql, "music", [w["qid"] for w in music.get("works", [])])
        added += common.fold_parts(queue, sparql, listed, "list", "music", FOLD_WHOLES, FOLD_STOP, recheck=covered)
        common.retriage(queue, "music", triage, common.domain_config(cfg, "music"))  # a floor drop now on the list
    finally:  # a failed source keeps the rows already written: the benchmark works among them are held all the same
        hold_benchmark(queue, cfg)
    return added


# ---- stage 4: the dossier ----

# lower-case fragments of the section headings worth reading, per language (matched at a word start)
HEADINGS: dict[str, tuple[str, ...]] = {
    "en": ("background", "composition", "writing", "recording", "lyrics", "text", "words", "poem", "libretto",
           "structure", "music", "theme", "meaning", "reception", "liturgical"),
    "it": ("contesto", "composizione", "scrittura", "registrazione", "testo", "parole", "poesia", "libretto",
           "struttura", "musica", "tema", "temi", "significato", "accoglienza", "ricezione", "liturgic"),
    "es": ("antecedentes", "contexto", "composición", "escritura", "grabación", "letra", "texto", "poema",
           "libreto", "estructura", "música", "tema", "significado", "recepción", "litúrgic"),
    "fr": ("contexte", "composition", "écriture", "enregistrement", "paroles", "texte", "poème", "livret",
           "structure", "musique", "thème", "signification", "accueil", "réception", "liturgi"),
    "de": ("hintergrund", "entstehung", "komposition", "text", "liedtext", "worte", "gedicht", "libretto",
           "aufbau", "struktur", "musik", "thema", "themen", "bedeutung", "rezeption", "liturgi"),
    "pt": ("antecedentes", "contexto", "composição", "escrita", "gravação", "letra", "texto", "palavras", "poema",
           "libreto", "estrutura", "música", "tema", "significado", "recepção", "litúrgic"),
}
# lists of recordings (a discography, not a song's recording history): never read, even when a word above matches
UNWANTED: dict[str, tuple[str, ...]] = {
    "en": ("recordings", "discography", "selected recordings"),
    "it": ("registrazioni", "incisioni", "discografia"),
    "es": ("grabaciones", "discografía"),
    "fr": ("enregistrements", "discographie"),
    "de": ("aufnahmen", "einspielungen", "diskografie", "diskographie"),
    "pt": ("gravações", "discografia"),
}
BIBLE_BOOK = "Q29154430"  # book of the Bible
CREATOR_PROPERTIES = ("P86", "P676", "P175")  # composer, lyricist, performer
WIKIDATA_FACTS = (("P86", "composer"), ("P676", "lyricist"), ("P175", "performer"))


def _wanted(heading: str, lang: str) -> bool:
    low = heading.lower()
    if any(re.search(rf"\b{re.escape(word)}", low) for word in UNWANTED[lang]):
        return False
    return any(re.search(rf"\b{re.escape(word)}", low) for word in HEADINGS[lang])


def _year(entity: dict) -> str | None:
    for prop in ("P577", "P571"):
        for claim in entity.get("claims", {}).get(prop, []):
            time = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("time", "")
            if match := re.match(r"[+-]?(\d+)-", time):
                return str(int(match.group(1)))
    return None


def wikidata_note(entity: dict, labels_of: Callable[[str], str | None],
                  is_bible_book: Callable[[str], bool] | None = None) -> dict | None:
    """One note of what Wikidata records about the work: composer, lyricist, performer, date, and the text it
    is based on (P144) or about (P921), with "a book of the Bible" when `is_bible_book(qid)` says so. Names
    only: never the words of a lyric or a liturgical text. None when there is nothing to say."""
    facts = []
    for prop, role in WIKIDATA_FACTS:
        names = [n for q in common.qids(entity, prop) if (n := labels_of(q))]
        if names:
            facts.append(f"{role}: {', '.join(names)}")
    if year := _year(entity):
        facts.append(f"date: {year}")
    for prop, role in (("P144", "based on"), ("P921", "about")):
        named = []
        for qid in common.qids(entity, prop):
            if name := labels_of(qid):
                named.append(f"{name} (a book of the Bible)" if is_bible_book and is_bible_book(qid) else name)
        if named:
            facts.append(f"{role}: {', '.join(named)}")
    if not facts:
        return None
    qid = entity.get("id", "")
    text = "; ".join(facts)
    return {"lang": "en", "url": f"https://www.wikidata.org/wiki/{qid}", "heading": "Wikidata",
            "text": text[0].upper() + text[1:] + "."}


def _label(wikidata, qid: str, lang: str = "en") -> str | None:
    return wikidata.entity(qid).get("labels", {}).get(lang, {}).get("value")


def _creator_names(entity: dict, lang: str, wikidata) -> list[str]:
    names = []
    for prop in CREATOR_PROPERTIES:
        for qid in common.qids(entity, prop):
            if label := _label(wikidata, qid, lang):
                names.append(label.lower())
    return names


def _part_pages(entity: dict, stage0: dict, wikidata) -> list[dict[str, str]]:
    """Sitelinks of each part of a whole: the stored `parts` (their stored sitelinks first), then the whole's
    other parts (P527)."""
    parts = stage0.get("parts")
    qids = list(dict.fromkeys([*(parts or {}), *common.qids(entity, "P527")]))
    return [(parts or {}).get(qid, {}).get("sitelinks") or common.entity_sitelinks(wikidata.entity(qid))
            for qid in qids]


def _text_pages(entity: dict, texts: dict[str, str], wikidata) -> list[dict[str, str]]:
    """Sitelinks of each text the work sets: what Wikidata says it is based on (P144), or, only when the item
    says nothing, the text `music.texts` names for it."""
    qids = common.qids(entity, "P144") or ([texts[entity["id"]]] if entity["id"] in texts else [])
    return [common.entity_sitelinks(wikidata.entity(qid)) for qid in qids]


def _page_notes(wikipedia, lang: str, page: str, label: str, **extra) -> list[dict]:
    """The lead (headed `label`) and wanted sections (headed "<label> / <heading>") of one page."""
    notes = []
    if lead := wikipedia.lead(page):
        notes.append({"lang": lang, "url": wikipedia.url(page), "heading": label, "text": lead, **extra})
    for heading, text in common.sections(wikipedia, page):
        if text and _wanted(heading, lang):
            notes.append({"lang": lang, "url": wikipedia.url(page), "heading": f"{label} / {heading}", "text": text,
                          **extra})
    return notes


def dossier(row, cfg: dict, wiki_for, wikidata) -> dict:
    """Stage 4: research notes {"notes": [{lang, url, heading, text}], "languages": {lang: notes}}.

    Languages are the original language (P407, when it is one of the six), then en, it, es, fr, de, pt, limited
    to those the work has a Wikipedia page in and to cfg['dossier_languages']. Per language: the lead and wanted
    sections of the work's page and of each part's page (headed "<part> / <heading>"); Wikiquote sections naming
    a composer, lyricist or performer; one Wikidata note (names and dates, never a text). Then, after every note
    about the work (so that they never push it out of the part the sacred screen reads), the lead and wanted
    sections of the page of each text the work sets (P144, or else cfg['music']['texts']), headed
    "Text set: <page>" and marked {"about": "text"}."""
    entity = {**wikidata.entity(row.qid), "id": row.qid}
    stage0 = row.data.get(0, {})
    original = next((film.ORIGINAL_LANGUAGES[q] for q in common.qids(entity, "P407")
                     if q in film.ORIGINAL_LANGUAGES), None)
    wanted = [l for l in dict.fromkeys([original, "en", "it", *common.LANGS]) if l and f"{l}wiki" in row.sitelinks]
    languages = wanted[:cfg["dossier_languages"]]
    notes = []
    parts = _part_pages(entity, stage0, wikidata)
    read = {lang: {row.sitelinks[f"{lang}wiki"]} for lang in languages}
    for lang in languages:
        wikipedia = wiki_for(lang, "wikipedia")
        title = row.sitelinks[f"{lang}wiki"]
        if lead := wikipedia.lead(title):
            notes.append({"lang": lang, "url": wikipedia.url(title), "heading": "Lead", "text": lead})
        for heading, text in common.sections(wikipedia, title):
            if text and _wanted(heading, lang):
                notes.append({"lang": lang, "url": wikipedia.url(title), "heading": heading, "text": text})
        for page in (p[f"{lang}wiki"] for p in parts if f"{lang}wiki" in p):
            if page not in read[lang]:
                read[lang].add(page)
                notes += _page_notes(wikipedia, lang, page, page)
        if lang in ("en", "it"):
            creators = _creator_names(entity, lang, wikidata)
            quote = wiki_for(lang, "wikiquote")
            for heading, text in common.sections(quote, title) if creators else []:
                if text and any(name in heading.lower() for name in creators):
                    notes.append({"lang": lang, "url": quote.url(title), "heading": heading, "text": text})
    note = wikidata_note(entity, lambda qid: _label(wikidata, qid),
                         lambda qid: BIBLE_BOOK in common.qids(wikidata.entity(qid), "P31"))
    notes += [note] if note else []
    texts = {t["work"]: t["text"] for t in cfg.get("music", {}).get("texts", [])}
    text_pages = _text_pages(entity, texts, wikidata)
    for lang in languages:
        wikipedia = wiki_for(lang, "wikipedia")
        for page in (p[f"{lang}wiki"] for p in text_pages if f"{lang}wiki" in p):
            if page not in read[lang]:
                read[lang].add(page)
                notes += _page_notes(wikipedia, lang, page, f"Text set: {page}", about="text")
    counts = {lang: sum(n["lang"] == lang and n["heading"] != "Wikidata" for n in notes) for lang in languages}
    return {"notes": notes, "languages": counts}


def dossier_stage(row, cfg: dict, wiki_for, wikidata) -> tuple[str, dict]:
    """Stage 4 function for run_stage: a non-calibration row with no Wikipedia or Wikiquote note about the work is
    dropped (the Wikidata note alone is a list of names, and the page of a text it sets is about the text, not
    evidence about the work). The drop keeps the notes, so that press notes can still make it a dossier."""
    result = dossier(row, cfg, wiki_for, wikidata)
    if not any(n["heading"] != "Wikidata" and n.get("about") != "text" for n in result["notes"]) \
            and not row.calibration:
        return "drop", {"reason": "empty dossier", **result}
    return "pass", result


# ---- calibration ----

def hold_benchmark(queue, cfg: dict) -> None:
    """Hold back the configured benchmark works, whatever source found them (see domains.hold_benchmarks)."""
    benchmark_code.hold(queue, "music", cfg.get("music", {}).get("benchmark", []))


def add_calibration(queue, sparql, qids: list[str], benchmark: list[dict] | None = None) -> int:
    """Add the music works SeminaVerbi already covers, flagged as calibration, and every benchmark work held back
    until `release-benchmark` (stage-0 data {"benchmark": True, "benchmark_kind": kind}, as benchmark.add makes
    it); returns the rows added. A QID that answers to no work class, or is a person or group, or belongs to
    another domain, is reported and skipped; a benchmark work need not be of a work class, and one that is
    released or already has a status is left alone."""
    benchmark = load_config()["music"].get("benchmark", []) if benchmark is None else benchmark
    benchmark_code.hold(queue, "music", benchmark)
    kinds = {b["qid"]: b["kind"] for b in benchmark}
    kinds = {qid: kind for qid, kind in kinds.items()
             if not common.other_domain(queue, qid, "music") and not benchmark_code.released(queue, qid)
             and not benchmark_code.settled(queue, "music", qid)}
    every = {b["qid"] for b in benchmark}  # released and settled ones too: only the benchmark pass may touch them
    qids = [qid for qid in qids if qid not in every and not common.other_domain(queue, qid, "music")]
    found: set[str] = set()
    added = 0
    for i in range(0, len(qids), common.CHUNK):
        values = f"  VALUES ?item {{ {common.values(qids[i:i + common.CHUNK])} }}\n"
        for cls in WORK_CLASSES:
            rows = common.run_query(sparql, "music", f"calibration ({cls})",
                                    common.query(values + f"  ?item wdt:P31/wdt:P279* wd:{cls} ."),
                                    limit=common.LIMIT)
            for row in rows:
                if row["item"] in found or _skippable(row):
                    continue
                labels, sitelinks, data = common.row_data(row)
                found.add(row["item"])
                added += queue.add(row["item"], "music", "calibration", labels, sitelinks, True, data)
    for qid in qids:
        if qid not in found:
            print(f"music calibration: {qid} skipped (a person or group)")
    for row in (r for r in benchmark_code.listed(sparql, "music", list(kinds)) if r["item"] in kinds):
        if _skippable(row):  # a band is no work here either; a work that is also of a group class stays
            print(f"music calibration: benchmark {row['item']} skipped (a person or group)")
            continue
        labels, sitelinks, data = common.row_data(row)
        data = {**data, "benchmark": True, "benchmark_kind": kinds[row["item"]]}
        added += queue.add(row["item"], "music", "calibration", labels, sitelinks, True, data)
    return added


def calibration_qids(wikis: dict, wikidata=None, tree: dict | None = None) -> tuple[list[str], list[str]]:
    """Wikidata QIDs of the articles in the music, musical theatre and opera categories of every wiki, and the
    'lang:Title' of those with no local item or no Wikipedia sitelink (reported, never guessed)."""
    wikidata = wikidata or WikidataClient()
    tree = tree or categories.load(Path(__file__).resolve().parents[2])
    return common.calibration_qids(wikis, wikidata, tree, {"music", "musical-theatre", "opera"})
