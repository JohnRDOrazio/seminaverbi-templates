import pytest
import re

from pipeline import load_config
from pipeline.domains import DOMAINS, common, music
from pipeline.queue import Queue, Row
from test_pipeline_film import (FakeSparql, FakeWikidataEntities, claim, entity, item, wiki_for_pages)

CFG = {"sitelink_floor": 10, "music": {"sitelink_floor": 10, "artist_sitelink_floor": 20}}


def mrow(sources, count, instance_of=("Q7366",), calibration=False, **data):
    return Row("Q1", "music", sources, {}, {}, calibration,
               data={0: {"count": count, "instance_of": list(instance_of), **data}})


def test_registry_has_music():
    assert DOMAINS["music"] is music


def test_floor_for_forms_and_a_higher_one_for_artist_only_rows():
    assert music.triage(mrow(["form"], 10), CFG)[0] == "pass"
    assert music.triage(mrow(["form"], 9), CFG) == ("drop", "9 sitelinks, under the floor of 10")
    assert music.triage(mrow(["artist"], 19), CFG) == ("drop", "19 sitelinks, under the floor of 20")
    assert music.triage(mrow(["artist", "genre"], 12), CFG)[0] == "pass"


def test_people_and_folded_parts_are_dropped():
    assert music.triage(mrow(["artist"], 90, ["Q5"]), CFG) == ("drop", "a person, not a work")
    assert music.triage(mrow(["artist"], 90, ["Q215380"]), CFG) == ("drop", "a person, not a work")
    assert music.triage(mrow(["form"], 40, folded_into="Q9"), CFG) == ("drop", "folded into Q9")


def test_recordings_are_dropped():
    assert music.triage(mrow(["form"], 40, ["Q3302947"]), CFG) == (
        "drop", "a recording or edition, not a work of its own")


def test_calibration_always_passes():
    assert music.triage(mrow(["calibration"], 1, calibration=True), CFG) == ("pass", "calibration")
    assert music.triage(mrow(["calibration"], 1, ["Q5"], calibration=True, folded_into="Q9"), CFG)[0] == "pass"


def test_owns_uses_the_music_classes(tmp_path):
    sparql = FakeSparql({"wd:Q7366": [{"sub": "Q7366"}]})
    assert music.owns(["Q7366"], sparql, tmp_path / "c.json")


def test_contract_constants():
    assert music.WORK_CLASSES[:4] == ("Q105543609", "Q7366", "Q482994", "Q484692")
    assert "Q134556" in music.WORK_CLASSES
    assert music.FOLD_WHOLES == ("Q105543609",) and music.FOLD_STOP == ("Q482994",)
    assert music.covered is common.covered_with_parts


def test_wording_has_the_four_connections():
    assert set(music.QUESTIONS["connections"]) == {"direct", "seeds", "entertainment", "none"}
    assert "song, verse or movement" in music.QUESTIONS["connection"]
    assert "song, verse or movement" in music.QUESTIONS["connections"]["seeds"]


def test_a_work_class_shields_a_row_from_the_recording_and_group_drops():
    assert music.triage(mrow(["form"], 40, ["Q7366", "Q3302947"]), CFG)[0] == "pass"
    assert music.triage(mrow(["form"], 40, ["Q3302947"]), CFG)[0] == "drop"
    assert music.triage(mrow(["form"], 40, ["Q482994", "Q215380"]), CFG)[0] == "pass"
    assert music.triage(mrow(["form"], 40, ["Q7366", "Q5"]), CFG) == ("drop", "a person, not a work")


# --- stage 0: candidates ---

@pytest.fixture
def q(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "CLOSURE_CACHE", tmp_path / "closure.json")
    return Queue(tmp_path / "q.db")


def test_each_source_tags_its_rows(q):
    sparql = FakeSparql({"wdt:P7937": [item("Q1", "A", 30, "Q7366")], "wdt:P136 ?genre": [item("Q2", "B", 30, "Q7366")],
                         "wdt:P175|wdt:P86|wdt:P676": [item("Q3", "C", 30, "Q7366")]})
    music.candidates(q, sparql, None, load_config())
    assert q.row("Q1").sources == ["form"] and q.row("Q2").sources == ["genre"] and q.row("Q3").sources == ["artist"]
    assert q.row("Q1").domain == "music"


def test_facet_rows_are_tagged_and_genres_are_not_repeated(q):
    sparql = FakeSparql({"wdt:P921|wdt:P144": [item("Q4", "D", 30, "Q7366")]})
    music.candidates(q, sparql, None, load_config())
    assert q.row("Q4").sources == ["facet"]
    assert not any("wdt:P136 ?genre" in x and "wdt:P921" in x for x in sparql.queries)


def test_no_subclass_path_in_candidate_queries(q):
    sparql = FakeSparql()
    music.candidates(q, sparql, None, load_config())
    assert any("wikibase:sitelinks" in x for x in sparql.queries)
    assert not any("wdt:P279*" in x for x in sparql.queries if "?sub" not in x)
    assert all("LIMIT 500" in x for x in sparql.queries if "wikibase:sitelinks" in x)


def test_a_song_does_not_fold_into_its_album(q):
    sparql = FakeSparql({"wdt:P7937": [item("Q10", "Song", 30, "Q7366")]})
    music.candidates(q, sparql, None, load_config())
    folds = [x for x in sparql.queries if "wdt:P361" in x]
    assert folds and all("FILTER NOT EXISTS" in x and "wd:Q482994" in x for x in folds)
    assert q.row("Q10") is not None and q.row("Q20") is None


def test_a_part_folds_into_its_composition(q):
    sparql = FakeSparql({"wdt:P7937": [item("Q10", "Kyrie", 30, "Q7366")],
                         "wdt:P361": [{"item": "Q10", "whole": "Q1"}],
                         "VALUES ?item { wd:Q1 }": [item("Q1", "Mass", 40, "Q105543609")]})
    music.candidates(q, sparql, None, load_config())
    assert q.row("Q1").sources == ["form"] and set(q.row("Q1").data[0]["parts"]) == {"Q10"}


def test_people_are_reported_not_queued(q, capsys):
    sparql = FakeSparql({"wdt:P7937": [item("Q5x", "P", 90, "Q5")]})
    music.candidates(q, sparql, None, load_config())
    assert q.row("Q5x") is None and "person" in capsys.readouterr().out


def test_groups_are_skipped_but_a_work_that_is_also_a_group_class_stays(q):
    sparql = FakeSparql({"wdt:P7937": [item("Q6", "Band", 90, "Q215380"), item("Q7", "Odd", 90, "Q7366 Q215380")]})
    music.candidates(q, sparql, None, load_config())
    assert q.row("Q6") is None and q.row("Q7") is not None


def test_an_item_of_another_domain_is_reported_and_left(q, capsys):
    q.add("Q8", "literature", "author", {}, {})
    sparql = FakeSparql({"wdt:P7937": [item("Q8", "Libretto", 90, "Q7366")]})
    music.candidates(q, sparql, None, load_config())
    assert q.row("Q8").domain == "literature" and "literature" in capsys.readouterr().out


# --- stage 4: the dossier ---

DC = {"dossier_languages": 3}


def drow(sitelinks, parts=None, calibration=False):
    data = {"count": 30, "instance_of": ["Q105543609"]}
    if parts is not None:
        data["parts"] = parts
    return Row("Q1", "music", ["form"], {}, sitelinks, calibration, data={0: data})


def test_dossier_reads_the_wanted_sections_and_the_parts():
    parts = {"P1": {"sitelinks": {"enwiki": "Kyrie"}, "count": 9}}
    pages = {("en", "wikipedia"): {"Mass": [("Background", "b"), ("Lyrics", "l"), ("Track listing", "t")],
                                   "Kyrie": [("Structure", "s"), ("Personnel", "x")], "#lead:Kyrie": "kyrie lead"}}
    d = music.dossier(drow({"enwiki": "Mass"}, parts), DC, wiki_for_pages(pages), FakeWikidataEntities({"Q1": entity()}))
    assert [n["heading"] for n in d["notes"]] == ["Background", "Lyrics", "Kyrie", "Kyrie / Structure"]
    assert d["languages"] == {"en": 4}


def test_a_whole_with_no_stored_parts_reads_its_parts_from_wikidata():
    wd = FakeWikidataEntities({"Q1": entity(P527=["P1"]), "P1": entity(sitelinks={"enwiki": "Kyrie"})})
    pages = {("en", "wikipedia"): {"Mass": [], "Kyrie": [("Music", "m")]}}
    d = music.dossier(drow({"enwiki": "Mass"}), DC, wiki_for_pages(pages), wd)
    assert [n["heading"] for n in d["notes"]] == ["Kyrie / Music"]


def test_the_original_language_comes_first():
    wd = FakeWikidataEntities({"Q1": entity(P407=["Q188"])})
    pages = {("en", "wikipedia"): {"M": [("Background", "e")]}, ("de", "wikipedia"): {"M de": [("Hintergrund", "d")]}}
    d = music.dossier(drow({"enwiki": "M", "dewiki": "M de"}), DC, wiki_for_pages(pages), wd)
    assert list(d["languages"]) == ["de", "en"]


def test_every_language_has_its_headings():
    assert set(music.HEADINGS) == set(common.LANGS)
    assert all(len(words) == len(music.HEADINGS["en"]) or len(words) >= 10 for words in music.HEADINGS.values())


def time_claim(year):
    return {"mainsnak": {"datavalue": {"value": {"time": f"+{year}-00-00T00:00:00Z"}}}}


def test_wikidata_note_names_the_psalm_it_sets():
    ent = entity("Miserere", P86=["Q100"], P144=["Q200"], P676=["Q300"], P175=["Q400"])
    ent["claims"]["P577"] = [time_claim(1638)]
    labels = {"Q100": "Allegri", "Q200": "Psalm 51", "Q300": "Anon", "Q400": "Choir"}
    note = music.wikidata_note({**ent, "id": "Q1"}, labels.get, is_bible_book=lambda qid: qid == "Q200")
    assert note["lang"] == "en" and note["heading"] == "Wikidata"
    assert note["url"] == "https://www.wikidata.org/wiki/Q1"
    for word in ("Allegri", "Anon", "Choir", "1638", "Psalm 51", "a book of the Bible"):
        assert word in note["text"]


def test_wikidata_note_without_facts_is_none():
    assert music.wikidata_note({"id": "Q1", **entity()}, {}.get) is None


def test_the_dossier_carries_one_wikidata_note_and_no_lyrics():
    ent = {"id": "Q1", **entity(P86=["Q100"], P921=["Q200"])}
    wd = FakeWikidataEntities({"Q1": ent, "Q100": entity("Allegri"), "Q200": entity("Gospel of John", P31=["Q29154430"])})
    d = music.dossier(drow({"enwiki": "M", "itwiki": "M it"}),
                      DC, wiki_for_pages({("en", "wikipedia"): {"M": [("Lyrics", "l")]},
                                          ("it", "wikipedia"): {"M it": [("Testo", "t")]}}), wd)
    wikidata_notes = [n for n in d["notes"] if n["heading"] == "Wikidata"]
    assert len(wikidata_notes) == 1 and "a book of the Bible" in wikidata_notes[0]["text"]
    assert d["languages"] == {"en": 1, "it": 1}


def test_dossier_stage_drops_an_empty_dossier_but_not_calibration():
    wd = FakeWikidataEntities({"Q1": entity(P86=["Q100"]), "Q100": entity("Bach")})
    pages = wiki_for_pages({("en", "wikipedia"): {"M": []}})
    outcome, data = music.dossier_stage(drow({"enwiki": "M"}), DC, pages, wd)
    assert (outcome, data["reason"]) == ("drop", "empty dossier")
    assert music.dossier_stage(drow({"enwiki": "M"}, calibration=True), DC, pages, wd)[0] == "pass"


def test_wikiquote_keeps_sections_naming_the_composer():
    wd = FakeWikidataEntities({"Q1": entity(P86=["Q100"]), "Q100": entity("Bach")})
    pages = {("en", "wikipedia"): {"M": []}, ("en", "wikiquote"): {"M": [("Bach", "q"), ("Other", "n")]}}
    d = music.dossier(drow({"enwiki": "M"}), DC, wiki_for_pages(pages), wd)
    assert [n["heading"] for n in d["notes"] if n["heading"] != "Wikidata"] == ["Bach"]


# --- calibration ---

def test_calibration_skips_people(q, capsys):
    sparql = FakeSparql({"VALUES ?item": [item("Q1", "Song", 20, "Q7366")]})  # Q2 (Bach) answers to no work class
    assert music.add_calibration(q, sparql, ["Q1", "Q2"]) == 1
    assert q.row("Q1").calibration and q.row("Q1").sources == ["calibration"] and q.row("Q2") is None
    assert "music calibration: Q2 skipped (a person or group)" in capsys.readouterr().out


def test_calibration_skips_a_person_the_query_returns(q, capsys):
    sparql = FakeSparql({"VALUES ?item": [item("Q2", "Bach", 90, "Q5")]})
    assert music.add_calibration(q, sparql, ["Q2"]) == 0
    assert "Q2 skipped" in capsys.readouterr().out


def test_calibration_roots_are_music_theatre_and_opera(monkeypatch):
    seen = {}
    monkeypatch.setattr(common, "calibration_qids", lambda wikis, wd, tree, roots: seen.update(roots=roots) or ([], []))
    music.calibration_qids({}, wikidata=object(), tree={})
    assert seen["roots"] == {"music", "musical-theatre", "opera"}


def test_music_candidate_queries_keep_the_floor_of_their_source(tmp_path, monkeypatch):
    from pipeline import load_config
    from pipeline.domains import common
    from pipeline.queue import Queue
    from test_pipeline_film import FakeSparql
    monkeypatch.setattr(common, "CLOSURE_CACHE", tmp_path / "closure.json")
    sparql = FakeSparql()
    music.candidates(Queue(tmp_path / "q.db"), sparql, None, load_config())
    bounded = [x for x in sparql.queries if "ORDER BY DESC(?sitelinks)" in x]
    artists = [x for x in bounded if "wdt:P175|wdt:P86|wdt:P676" in x]
    assert artists and all("FILTER(?sitelinks >= 20)" in x for x in artists)
    assert all("FILTER(?sitelinks >= 10)" in x for x in bounded if x not in artists)


# --- review fixes (PR #57) ---

def test_stored_parts_do_not_hide_the_other_parts_of_the_whole():
    wd = FakeWikidataEntities({"Q1": entity(P527=["P1", "P2"]), "P2": entity(sitelinks={"enwiki": "Gloria"})})
    pages = {("en", "wikipedia"): {"Mass": [], "Kyrie": [("Music", "k")], "Gloria": [("Music", "g")]}}
    parts = {"P1": {"sitelinks": {"enwiki": "Kyrie"}, "count": 9}}
    d = music.dossier(drow({"enwiki": "Mass"}, parts), DC, wiki_for_pages(pages), wd)
    assert [n["heading"] for n in d["notes"] if n["heading"] != "Wikidata"] == ["Kyrie / Music", "Gloria / Music"]


def test_calibration_skips_a_qid_of_another_domain(q, capsys):
    q.add("Q8", "literature", "author", {}, {}, data={"count": 30})
    q.set_outcome("Q8", 2, "drop", {"reason": "x"})
    sparql = FakeSparql({"VALUES ?item": [item("Q8", "Song", 50, "Q7366")]})
    assert music.add_calibration(q, sparql, ["Q8"]) == 0
    row = q.row("Q8")
    assert row.domain == "literature" and row.calibration is False and row.outcomes[2] == "drop"
    assert "already a literature candidate" in capsys.readouterr().out


def test_calibration_still_upgrades_a_music_row(q):
    q.add("Q8", "music", "form", {}, {}, data={"count": 30})
    music.add_calibration(q, FakeSparql({"VALUES ?item": [item("Q8", "Song", 50, "Q7366")]}), ["Q8"])
    assert q.row("Q8").calibration


# --- the benchmark (as art and architecture) ---

def test_benchmark_rows_are_flagged_and_held_back(q):
    sparql = FakeSparql({"VALUES ?item": [item("Q1", "Song", 50, "Q7366"), item("Q2", "Hallelujah", 50, "Q7366")]})
    music.add_calibration(q, sparql, ["Q1"], benchmark=[{"qid": "Q2", "name": "Hallelujah", "kind": "strong"}])
    two = q.row("Q2")
    assert two.calibration and two.data[0]["benchmark"] and two.data[0]["benchmark_kind"] == "strong"
    assert q.row("Q1").calibration and not q.row("Q1").data[0].get("benchmark")
    assert "Q2" not in [r.qid for r in q.open_rows("music")]


def test_a_benchmark_work_need_not_be_of_a_work_class(q):
    sparql = FakeSparql({"VALUES ?item { wd:Q2 }": [item("Q2", "Messiah", 40, "Q182832")]})
    assert music.add_calibration(q, sparql, [], benchmark=[{"qid": "Q2", "name": "x", "kind": "control"}]) == 1
    assert q.row("Q2").data[0]["benchmark_kind"] == "control"


def test_the_benchmark_defaults_to_the_config(q, monkeypatch):
    monkeypatch.setattr(music, "load_config", lambda: {"music": {"benchmark": [{"qid": "Q2", "name": "x", "kind": "implicit"}]}})
    music.add_calibration(q, FakeSparql({"VALUES ?item { wd:Q2 }": [item("Q2", "B", 40, "Q7366")]}), [])
    assert q.row("Q2").data[0]["benchmark"]


def test_a_benchmark_row_with_a_status_is_left_alone(q, capsys):
    q.add("Q2", "music", "form", {"en": "B"}, {"enwiki": "B"}, data={"count": 30})
    q.set_status("Q2", "open")
    music.add_calibration(q, FakeSparql({"VALUES ?item": [item("Q2", "B", 50, "Q7366")]}), [],
                          benchmark=[{"qid": "Q2", "name": "x", "kind": "strong"}])
    assert q.row("Q2").calibration is False and not q.row("Q2").data[0].get("benchmark")
    assert "already open" in capsys.readouterr().out


def test_candidates_hold_back_an_unreleased_benchmark_work(q):
    cfg = load_config()
    cfg["music"]["benchmark"] = [{"qid": "Q1", "name": "x", "kind": "strong"}]
    sparql = FakeSparql({"wdt:P7937|wdt:P136|wdt:P31": [item("Q1", "A", 30, "Q7366"), item("Q3", "C", 30, "Q7366")]})
    music.candidates(q, sparql, None, cfg)
    one = q.row("Q1")
    assert one.calibration and one.data[0]["benchmark"] and one.data[0]["benchmark_kind"] == "strong"
    assert q.row("Q3").calibration is False
    assert "Q1" not in [r.qid for r in q.open_rows("music")]


def test_music_is_held_by_hold_benchmarks(q):
    from pipeline.domains import hold_benchmarks
    q.add("Q1", "music", "form", {"en": "A"}, {"enwiki": "A"}, data={"count": 30})
    hold_benchmarks(q, {"music": {"benchmark": [{"qid": "Q1", "name": "x", "kind": "strong"}]}})
    assert q.row("Q1").calibration and q.row("Q1").data[0]["benchmark"]


def test_the_configured_benchmark_is_the_approved_list():
    cfg = load_config()
    bench = cfg["music"]["benchmark"]
    assert len(bench) == 26 and len({b["qid"] for b in bench}) == 26
    assert {b["kind"] for b in bench} == {"strong", "implicit", "control", "critique"}
    assert all(b["qid"].startswith("Q") and b["name"] for b in bench)
    kinds = {b["qid"]: b["kind"] for b in bench}
    assert kinds["Q575007"] == "control" and kinds["Q1971"] == "critique"  # Antichrist Superstar; Imagine, to critique
    assert "Q575007" in {w["qid"] for w in cfg["never_propose"]}
    assert kinds["Q969635"] == kinds["Q605342"] == "critique"  # Hallelujah; Sympathy for the Devil
    assert {"Q1971", "Q969635", "Q605342"} <= {w["qid"] for w in cfg["sacred_cleared"]}


def test_a_released_benchmark_work_is_not_made_calibration_again(q):
    bench = [{"qid": "Q2", "name": "x", "kind": "strong"}]
    sparql = FakeSparql({"VALUES ?item": [item("Q2", "B", 50, "Q7366")]})
    music.add_calibration(q, sparql, [], benchmark=bench)
    for stage in (1, 2):
        q.set_outcome("Q2", stage, "pass", {})
    assert q.release_calibration("Q2")
    assert music.add_calibration(q, sparql, ["Q2"], benchmark=bench) == 0  # also in a calibration category
    row = q.row("Q2")
    assert row.calibration is False and row.data[0]["released"]


def test_a_settled_benchmark_work_is_left_out_of_the_ordinary_calibration(q):
    q.add("Q2", "music", "form", {"en": "B"}, {"enwiki": "B"}, data={"count": 30})
    q.set_status("Q2", "open")
    music.add_calibration(q, FakeSparql({"VALUES ?item": [item("Q2", "B", 50, "Q7366")]}), ["Q2"],
                          benchmark=[{"qid": "Q2", "name": "x", "kind": "strong"}])
    assert q.row("Q2").calibration is False


class FailingFirst(FakeSparql):
    def select(self, query):
        self.queries.append(query)
        raise RuntimeError("timeout")


def test_benchmark_rows_are_held_when_the_first_candidate_query_fails(q, tmp_path, monkeypatch):
    monkeypatch.setattr(common, "CLOSURE_CACHE", tmp_path / "closure.json")
    q.add("Q1", "music", "form", {"en": "A"}, {"enwiki": "A"}, data={"count": 30})
    cfg = load_config()
    cfg["music"]["benchmark"] = [{"qid": "Q1", "name": "x", "kind": "strong"}]
    with pytest.raises(RuntimeError, match="timeout"):
        music.candidates(q, FailingFirst(), None, cfg)
    assert q.row("Q1").calibration and "Q1" not in [r.qid for r in q.open_rows("music")]


def test_a_benchmark_qid_that_is_a_band_is_skipped(q, capsys):
    sparql = FakeSparql({"VALUES ?item { wd:Q2 }": [item("Q2", "Band", 50, "Q215380")]})
    assert music.add_calibration(q, sparql, [], benchmark=[{"qid": "Q2", "name": "x", "kind": "strong"}]) == 0
    assert q.row("Q2") is None and "benchmark Q2 skipped" in capsys.readouterr().out


def test_the_words_of_a_song_are_read_and_a_list_of_recordings_is_not():
    pages = {("en", "wikipedia"): {"M": [("Words", "w"), ("Recording", "r"), ("Recordings", "x"),
                                         ("Discography", "d")]},
             ("it", "wikipedia"): {"M it": [("Parole", "p"), ("Registrazione", "r"),
                                            ("Registrazioni dal vivo", "x"), ("Incisioni in studio", "x")]}}
    d = music.dossier(drow({"enwiki": "M", "itwiki": "M it"}), DC, wiki_for_pages(pages),
                      FakeWikidataEntities({"Q1": entity()}))
    assert [n["heading"] for n in d["notes"]] == ["Words", "Recording", "Parole", "Registrazione"]


@pytest.mark.parametrize("lang, recordings, recording", [
    ("en", "Recordings", "Recording"), ("it", "Registrazioni", "Registrazione"), ("es", "Grabaciones", "Grabación"),
    ("fr", "Enregistrements", "Enregistrement"), ("de", "Aufnahmen", "Entstehung"), ("pt", "Gravações", "Gravação")])
def test_every_language_skips_lists_of_recordings(lang, recordings, recording):
    assert not music._wanted(recordings, lang) and music._wanted(recording, lang)


def test_every_language_has_its_recording_lists():
    assert set(music.UNWANTED) == set(common.LANGS)


def test_the_dossier_reads_the_text_the_work_is_based_on():
    wd = FakeWikidataEntities({"Q1": entity(P144=["T1"]), "T1": entity(sitelinks={"enwiki": "Psalm 51"})})
    pages = {("en", "wikipedia"): {"M": [], "Psalm 51": [("Text", "have mercy"), ("Recordings", "x")],
                                   "#lead:Psalm 51": "psalm lead"}}
    d = music.dossier(drow({"enwiki": "M"}), DC, wiki_for_pages(pages), wd)
    assert [(n["heading"], n["text"], n.get("about")) for n in d["notes"] if n["heading"] != "Wikidata"] == [
        ("Text set: Psalm 51", "psalm lead", "text"), ("Text set: Psalm 51 / Text", "have mercy", "text")]


def test_the_text_set_comes_after_every_note_about_the_work():
    wd = FakeWikidataEntities({"Q1": entity(P144=["T1"], P86=["Q100"]), "Q100": entity("Allegri"),
                               "T1": entity(sitelinks={"enwiki": "Psalm 51", "itwiki": "Salmo 51"})})
    pages = {("en", "wikipedia"): {"M": [("Background", "b")], "Psalm 51": [], "#lead:Psalm 51": "ps"},
             ("en", "wikiquote"): {"M": [("Allegri", "q")]},
             ("it", "wikipedia"): {"M it": [("Testo", "t")], "Salmo 51": [], "#lead:Salmo 51": "sal"}}
    d = music.dossier(drow({"enwiki": "M", "itwiki": "M it"}), DC, wiki_for_pages(pages), wd)
    assert [n["heading"] for n in d["notes"] if n["heading"] != "Wikidata"] == [
        "Background", "Allegri", "Testo", "Text set: Psalm 51", "Text set: Salmo 51"]


def test_a_text_set_alone_does_not_save_an_empty_dossier():
    wd = FakeWikidataEntities({"Q1": entity(P144=["T1"]), "T1": entity(sitelinks={"enwiki": "Psalm 51"})})
    pages = wiki_for_pages({("en", "wikipedia"): {"M": [], "Psalm 51": [], "#lead:Psalm 51": "ps"}})
    outcome, data = music.dossier_stage(drow({"enwiki": "M"}), DC, pages, wd)
    assert (outcome, data["reason"]) == ("drop", "empty dossier")
    assert [n["heading"] for n in data["notes"]] == ["Text set: Psalm 51"]  # kept, for the press to rescue


def test_the_configured_text_is_read_when_wikidata_names_none():
    wd = FakeWikidataEntities({"Q1": entity(), "T2": entity(sitelinks={"enwiki": "Stabat Mater"})})
    pages = {("en", "wikipedia"): {"M": [], "Stabat Mater": [], "#lead:Stabat Mater": "Mary at the cross"}}
    cfg = {**DC, "music": {"texts": [{"work": "Q1", "text": "T2", "name": "test"}]}}
    d = music.dossier(drow({"enwiki": "M"}), cfg, wiki_for_pages(pages), wd)
    assert [(n["heading"], n["text"]) for n in d["notes"]] == [("Text set: Stabat Mater", "Mary at the cross")]
    assert music.dossier(drow({"enwiki": "M"}), DC, wiki_for_pages(pages), wd)["notes"] == []


def test_the_configured_texts_belong_to_benchmark_works():
    music_cfg = load_config()["music"]
    works = {b["qid"] for b in music_cfg["benchmark"]}
    texts = music_cfg["texts"]
    assert {t["work"] for t in texts} == {"Q643347", "Q207875", "Q379111"}
    assert all(t["work"] in works and re.fullmatch(r"Q\d+", t["text"]) and t["name"] for t in texts)


def test_the_wikidata_facts_come_before_the_text_set():
    wd = FakeWikidataEntities({"Q1": entity(P144=["T1"], P86=["Q100"]), "Q100": entity("Allegri"),
                               "T1": entity("Psalm 51", sitelinks={"enwiki": "Psalm 51"})})
    pages = {("en", "wikipedia"): {"M": [("Background", "b")], "Psalm 51": [], "#lead:Psalm 51": "ps"}}
    d = music.dossier(drow({"enwiki": "M"}), DC, wiki_for_pages(pages), wd)
    assert [n["heading"] for n in d["notes"]] == ["Background", "Wikidata", "Text set: Psalm 51"]
    assert d["languages"] == {"en": 2}


def test_the_configured_text_is_only_a_fallback_for_wikidata():
    wd = FakeWikidataEntities({"Q1": entity(P144=["T1"]), "T1": entity(sitelinks={"enwiki": "Psalm 51"}),
                               "T2": entity(sitelinks={"enwiki": "Other"})})
    pages = {("en", "wikipedia"): {"M": [], "Psalm 51": [], "#lead:Psalm 51": "ps",
                                   "Other": [], "#lead:Other": "other"}}
    cfg = {**DC, "music": {"texts": [{"work": "Q1", "text": "T2", "name": "test"}]}}
    d = music.dossier(drow({"enwiki": "M"}), cfg, wiki_for_pages(pages), wd)
    assert [n["heading"] for n in d["notes"] if n["heading"] != "Wikidata"] == ["Text set: Psalm 51"]


# --- anthems: secular hymns are not a form of their own ---

def _form_values(sparql):
    query = next(x for x in sparql.queries if "VALUES ?f" in x)
    return set(re.findall(r"wd:(Q\d+)", query.split("VALUES ?f", 1)[1].split("}", 1)[0]))


def test_the_anthem_classes_leave_the_forms_but_the_kept_ones_stay(q):
    closure = {  # hymn > secular hymn > national anthem; hymn > anthem > coronation anthem
        "wd:Q484692 .": [{"sub": s} for s in ("Q484692", "Q48727903", "Q23691", "Q541947", "Q1134562", "Q856713")],
        "wd:Q48727903 .": [{"sub": s} for s in ("Q48727903", "Q23691")],
        "wd:Q541947 .": [{"sub": s} for s in ("Q541947", "Q1134562")],
        "wd:Q1134562 .": [{"sub": "Q1134562"}],
    }
    sparql = FakeSparql(closure)
    cfg = load_config()
    cfg["music"] = {**cfg["music"], "excluded_forms": ["Q48727903", "Q541947"], "kept_forms": ["Q1134562"]}
    music.candidates(q, sparql, None, cfg)
    values = _form_values(sparql)
    assert {"Q484692", "Q856713", "Q1134562"} <= values
    assert not values & {"Q48727903", "Q23691", "Q541947"}


def test_the_config_leaves_out_secular_hymns_and_anthems_and_keeps_coronation_and_freedom_songs():
    music_cfg = load_config()["music"]
    assert set(music_cfg["excluded_forms"]) == {"Q48727903", "Q541947", "Q10811025", "Q9184793"}
    assert set(music_cfg["kept_forms"]) == {"Q1134562", "Q5124548"}


# --- the curated works ---

def test_a_listed_work_passes_triage_under_the_floor():
    assert music.triage(mrow(["list"], 2), CFG)[0] == "pass"
    assert music.triage(mrow(["list", "form"], 2), CFG)[0] == "pass"


def test_listed_music_works_are_queued_by_qid(q):
    cfg = load_config()
    cfg["music"] = {**cfg["music"], "works": [{"qid": "Q7", "name": "x"}]}
    sparql = FakeSparql({"wdt:P361": [], "VALUES ?item { wd:Q7 }": [item("Q7", "Listed", 3, "Q7366")]})
    music.candidates(q, sparql, None, cfg)
    assert q.row("Q7").sources == ["list"]


def test_the_religious_anthems_are_on_the_music_list():
    works = {w["qid"] for w in load_config()["music"]["works"]}
    assert {"Q2436991", "Q1991711", "Q190226", "Q17069020", "Q489607", "Q1148469"} <= works


def test_a_floor_drop_that_joins_the_list_is_triaged_again(q):
    q.add("Q7", "music", "artist", {}, {}, False, {"count": 3, "instance_of": ["Q7366"]})
    q.set_outcome("Q7", 1, "pass")
    q.set_outcome("Q7", 2, "drop", {"reason": "3 sitelinks, under the floor of 20"})
    cfg = load_config()
    cfg["music"] = {**cfg["music"], "works": [{"qid": "Q7", "name": "x"}]}
    sparql = FakeSparql({"wdt:P361": [], "VALUES ?item { wd:Q7 }": [item("Q7", "Listed", 3, "Q7366")]})
    music.candidates(q, sparql, None, cfg)
    row = q.row("Q7")
    assert "list" in row.sources and 2 not in row.outcomes and row.outcomes[1] == "pass"


ANTHEMS = {"Q23691"}
ANTHEM = music.ANTHEM_REASON


def test_an_anthem_is_dropped_at_triage_unless_listed():
    assert music.triage(mrow(["genre"], 50, ("Q105543609", "Q23691"), anthem=True), CFG) == ("drop", ANTHEM)
    listed = {**CFG, "music": {**CFG["music"], "works": [{"qid": "Q1", "name": "x"}]}}
    assert music.triage(mrow(["genre"], 50, ("Q105543609", "Q23691"), anthem=True), listed)[0] == "pass"
    assert music.triage(mrow(["genre"], 50, ("Q105543609",)), CFG)[0] == "pass"


def _staged(q, qid, instance_of, stage2=None, reason=""):
    q.add(qid, "music", "genre", {}, {}, False, {"count": 50, "instance_of": instance_of})
    q.set_outcome(qid, 1, "pass")
    if stage2:
        q.set_outcome(qid, 2, stage2, {"reason": reason})
        q.set_outcome(qid, 3, "pass")


def test_mark_anthems_flags_and_reopens_a_passed_anthem(q):
    _staged(q, "Q7", ["Q105543609", "Q23691"], "pass")
    assert music.mark_anthems(q, ANTHEMS, {"works": []}) == 1
    row = q.row("Q7")
    assert row.data[0]["anthem"] is True and 2 not in row.outcomes and 3 not in row.outcomes
    assert music.triage(row, CFG) == ("drop", ANTHEM)


def test_mark_anthems_reopens_an_anthem_drop_that_is_now_listed(q):
    _staged(q, "Q7", ["Q23691"], "drop", ANTHEM)
    assert music.mark_anthems(q, ANTHEMS, {"works": [{"qid": "Q7", "name": "x"}]}) == 1
    assert 2 not in q.row("Q7").outcomes


def test_mark_anthems_leaves_a_hand_drop_of_an_untyped_anthem_and_a_skip(q):
    _staged(q, "Q7", ["Q105543609"], "drop", ANTHEM)
    _staged(q, "Q8", ["Q23691"], "pass")
    q.set_outcome("Q8", 2, "drop", {"reason": "x", "skipped": True})
    _staged(q, "Q9", ["Q23691"], "drop", ANTHEM)
    assert music.mark_anthems(q, ANTHEMS, {"works": []}) == 0
    assert q.row("Q7").outcomes[2] == "drop" and q.row("Q8").outcomes[2] == "drop"
    assert q.row("Q9").data[0]["anthem"] is True


def test_before_triage_marks_a_genre_anthem(q, tmp_path, monkeypatch):
    monkeypatch.setattr(common, "CLOSURE_CACHE", tmp_path / "closure.json")
    q.add("Q7", "music", "genre", {}, {}, False, {"count": 50, "instance_of": ["Q105543609", "Q23691"]})
    q.set_outcome("Q7", 1, "pass")
    q.set_outcome("Q7", 2, "pass")
    sparql = FakeSparql({"wd:Q48727903": [{"sub": "Q23691"}], "wd:": []})
    assert music.before_triage(q, sparql, load_config()) == 1
    assert q.row("Q7").data[0]["anthem"] is True and 2 not in q.row("Q7").outcomes


def test_mark_anthems_reopens_an_anthem_taken_off_the_list(q):
    _staged(q, "Q7", ["Q23691"], "pass")
    q.set_outcome("Q7", 3, "pass", {"skipped": "curated list"})  # the quick check's marker, not the author's skip
    assert not q.row("Q7").skipped
    assert music.mark_anthems(q, ANTHEMS, {"works": []}) == 1
    assert 2 not in q.row("Q7").outcomes
