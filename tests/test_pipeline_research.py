import json

import pytest

from pipeline import research
from pipeline.research import ResearchError, load, notes, problems, research_dir


def valid(qid="Q1", **over):
    data = {
        "qid": qid, "researched": "2026-12-26",
        "lyrics": {"summary": "A prayer for a friend who has died.", "lang": "it",
                   "url": "https://example.org/lyrics", "lines": ["first short line", "second short line"]},
        "commentaries": [{"source": "Avvenire (2019-01-04)", "title": "De André and the Gospel",
                          "url": "https://example.org/a", "lang": "it", "summary": "Reads it as a psalm.",
                          "quote": "a psalm of the poor", "stance": "positive"}],
    }
    data.update(over)
    return data


def write(tmp_path, data, name=None):
    path = tmp_path / f"{name or data['qid']}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_research_dir_is_beside_the_db(tmp_path):
    assert research_dir(tmp_path / "pipeline.sqlite") == tmp_path / "research"


def test_a_valid_file_becomes_a_lyrics_note_and_one_note_per_commentary(tmp_path):
    write(tmp_path, valid())
    data = load(tmp_path, "Q1")
    lyrics, comment = notes(data)
    assert lyrics == {"lang": "it", "url": "https://example.org/lyrics", "heading": "Lyrics (summary)",
                      "label": "Lyrics (summary)", "about": "research",
                      "text": "A prayer for a friend who has died.\n\n“first short line”\n\n“second short line”"}
    assert comment == {"lang": "it", "url": "https://example.org/a", "heading": "Commentary: Avvenire (2019-01-04)",
                       "label": "Avvenire (2019-01-04): De André and the Gospel", "about": "research",
                       "stance": "positive", "text": "Reads it as a psalm.\n\n“a psalm of the poor”"}


def test_more_than_four_lines_is_refused(tmp_path):
    data = valid()
    data["lyrics"]["lines"] = ["a", "b", "c", "d", "e"]
    assert any("lines" in p for p in problems(data, "Q1"))
    write(tmp_path, data)
    with pytest.raises(ResearchError, match="Q1.json"):
        load(tmp_path, "Q1")


def test_a_line_or_quote_over_25_words_is_refused():
    long = " ".join(["word"] * 26)
    data = valid()
    data["lyrics"]["lines"] = [long]
    assert any("25 words" in p for p in problems(data, "Q1"))
    data = valid()
    data["commentaries"][0]["quote"] = long
    assert any("25 words" in p for p in problems(data, "Q1"))
    data["commentaries"][0]["quote"] = " ".join(["word"] * 25)
    assert problems(data, "Q1") == []


def test_an_unknown_stance_is_refused():
    data = valid()
    data["commentaries"][0]["stance"] = "neutral"
    assert any("stance" in p for p in problems(data, "Q1"))


def test_a_file_for_another_qid_is_refused(tmp_path):
    write(tmp_path, valid("Q2"), name="Q1")
    with pytest.raises(ResearchError, match="Q2"):
        load(tmp_path, "Q1")


def test_no_file_is_none(tmp_path):
    assert load(tmp_path, "Q1") is None
    assert load(tmp_path / "absent", "Q1") is None


def test_malformed_json_raises_research_error_naming_the_file(tmp_path):
    (tmp_path / "Q1.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ResearchError, match="Q1.json"):
        load(tmp_path, "Q1")


def test_a_commentary_without_a_quote_is_its_summary():
    data = valid()
    del data["commentaries"][0]["quote"]
    assert problems(data, "Q1") == []
    assert notes(data)[1]["text"] == "Reads it as a psalm."


def test_lyrics_are_optional_and_commentaries_too_but_not_both():
    data = valid()
    del data["lyrics"]
    assert problems(data, "Q1") == [] and [n["heading"] for n in notes(data)] == ["Commentary: Avvenire (2019-01-04)"]
    data = valid(commentaries=[])
    assert problems(data, "Q1") == [] and [n["heading"] for n in notes(data)] == ["Lyrics (summary)"]
    data = valid(commentaries=[])
    del data["lyrics"]
    assert problems(data, "Q1")


def test_a_note_needs_a_url_and_a_summary():
    data = valid()
    data["commentaries"][0]["url"] = ""
    assert any("url" in p for p in problems(data, "Q1"))
    data = valid()
    data["lyrics"]["summary"] = " "
    assert any("summary" in p for p in problems(data, "Q1"))
    assert research.MAX_LINES == 4 and research.MAX_WORDS == 25


# ---- in the dossier (stage 4) ----

from pipeline import __main__ as cli  # noqa: E402
from pipeline.press.store import Mention, PressStore  # noqa: E402
from pipeline.queue import Queue  # noqa: E402

WIKI = {"notes": [{"lang": "en", "url": "https://en.wikipedia.org/wiki/F", "heading": "Lead", "text": "t"}],
        "languages": {"en": 1}}


def stage4(tmp_path, monkeypatch, outcome="pass", data=None, press=False, file=None):
    queue = Queue(tmp_path / "pipeline.sqlite")
    if file is not None:
        (tmp_path / "research").mkdir()
        (tmp_path / "research" / "Q1.json").write_text(file, encoding="utf-8")
    if press:
        store = PressStore.of(queue)
        store.add_article("http://press/1", "avvenire", "it", "T", "2026-03-01")
        store.add_mention(Mention("http://press/1", "Q1", "L", "work", "music", 0.9, ["x y"], "candidate"))

    class Dom:
        __name__ = "pipeline.domains.music"

        @staticmethod
        def dossier_stage(row, cfg, wiki_for, wikidata):
            return outcome, json.loads(json.dumps(WIKI if data is None else data))

    monkeypatch.setattr(cli, "_wikidata", lambda: None)
    queue.add("Q1", "music", "s", {"en": "F"}, {})
    row = queue._rows("qid=?", ("Q1",))[0]
    return cli._stage_functions(Dom, queue, {})[4](row)


def test_research_notes_come_before_the_press_and_the_domain_notes(tmp_path, monkeypatch):
    outcome, data = stage4(tmp_path, monkeypatch, press=True, file=json.dumps(valid()))
    assert outcome == "pass"
    assert [n["url"] for n in data["notes"]] == ["https://example.org/lyrics", "https://example.org/a",
                                                 "http://press/1", "https://en.wikipedia.org/wiki/F"]


def test_research_notes_save_an_empty_dossier(tmp_path, monkeypatch):
    outcome, data = stage4(tmp_path, monkeypatch, "drop", {"reason": "empty dossier", "notes": [], "languages": {}},
                           file=json.dumps(valid()))
    assert outcome == "pass" and "reason" not in data and len(data["notes"]) == 2


def test_another_drop_stays_dropped_with_research(tmp_path, monkeypatch):
    assert stage4(tmp_path, monkeypatch, "drop", {"reason": "other"}, file=json.dumps(valid())) == \
        ("drop", {"reason": "other"})


def test_a_broken_research_file_leaves_the_dossier_without_research_and_says_so(tmp_path, monkeypatch, capsys):
    assert stage4(tmp_path, monkeypatch, file="{not json") == ("pass", WIKI)
    assert "Q1.json" in capsys.readouterr().err


def test_languages_are_counted_over_the_merged_notes(tmp_path, monkeypatch):
    _, data = stage4(tmp_path, monkeypatch, press=True, file=json.dumps(valid()))
    assert data["languages"] == {"en": 1, "it": 3}


def test_no_research_file_leaves_the_domain_output_untouched(tmp_path, monkeypatch):
    assert stage4(tmp_path, monkeypatch) == ("pass", WIKI)


# ---- research todo / check ----

from pipeline.research import todo  # noqa: E402


def own(chars):
    return {"lang": "en", "url": "u", "heading": "Lead", "text": "x" * chars}


def row_with(queue, qid, notes, stage5=None, calibration=False, domain="music"):
    queue.add(qid, domain, "s", {"en": qid}, {}, calibration=calibration)
    queue.set_outcome(qid, 4, "pass", {"notes": notes, "languages": {"en": len(notes)}})
    if stage5 is not None:
        queue.set_outcome(qid, 5, "pass", stage5)


def s5(best=0.2, direct=0.1, kept=()):
    return {"theme_scores": {"faith": best}, "themes": [{"key": k, "p": 0.9} for k in kept],
            "connection": {"choice": "direct", "probabilities": {"direct": direct}}}


def reasons(queue, tmp_path, **kw):
    return [(r.qid, why) for r, why in todo(queue, "music", tmp_path, **kw)]


def test_todo_lists_a_thin_dossier(tmp_path):
    q = Queue(":memory:")
    row_with(q, "Q1", [own(1500), {"lang": "en", "url": "w", "heading": "Wikidata", "text": "x" * 900},
                       {**own(900), "about": "text"}, {**own(900), "label": "press"}])
    assert reasons(q, tmp_path) == [("Q1", "thin dossier (1500 chars)")]


def test_todo_lists_a_best_theme_near_the_line_without_direct_pass(tmp_path):
    q = Queue(":memory:")
    row_with(q, "Q1", [own(5000)], s5(best=0.42))
    row_with(q, "Q2", [own(5000)], s5(best=0.42, direct=0.85))
    assert reasons(q, tmp_path) == [("Q1", "best theme 0.42")]


def test_todo_lists_a_direct_connection_near_the_line(tmp_path):
    q = Queue(":memory:")
    row_with(q, "Q1", [own(5000)], s5(best=0.2, direct=0.68))
    assert reasons(q, tmp_path) == [("Q1", "direct 0.68")]


def test_todo_skips_a_researched_work_and_clear_cases(tmp_path):
    q = Queue(":memory:")
    row_with(q, "Q1", [own(100)])
    write(tmp_path, valid("Q1"))
    row_with(q, "Q2", [own(5000)], s5(best=0.9, kept=("faith",)))
    row_with(q, "Q3", [own(5000)], s5(best=0.1, direct=0.1))
    row_with(q, "Q4", [own(100)], domain="film")
    row_with(q, "Q5", [own(100)], calibration=True)
    assert reasons(q, tmp_path) == []


def test_todo_without_stage_5_uses_the_dossier_length_only(tmp_path):
    q = Queue(":memory:")
    row_with(q, "Q1", [own(5000)])
    row_with(q, "Q2", [own(10)])
    assert reasons(q, tmp_path) == [("Q2", "thin dossier (10 chars)")]


def test_todo_calibration_lists_every_benchmark_row_without_a_file(tmp_path):
    q = Queue(":memory:")
    row_with(q, "Q1", [own(5000)], s5(best=0.9, kept=("faith",)), calibration=True)
    row_with(q, "Q2", [own(5000)], calibration=True)
    write(tmp_path, valid("Q2"))
    row_with(q, "Q3", [own(10)])
    assert reasons(q, tmp_path, calibration=True) == [("Q1", "benchmark")]


def test_check_returns_1_and_names_a_bad_file(tmp_path, capsys):
    db = tmp_path / "pipeline.sqlite"
    (tmp_path / "research").mkdir()
    write(tmp_path / "research", valid("Q1"))
    assert cli.main(["--db", str(db), "research", "check"]) == 0
    assert "research check: 1 files valid" in capsys.readouterr().out
    (tmp_path / "research" / "Q2.json").write_text("{", encoding="utf-8")
    assert cli.main(["--db", str(db), "research", "check"]) == 1
    assert "Q2.json" in capsys.readouterr().out


def test_the_todo_command_prints_one_line_per_work_and_a_count(tmp_path, capsys):
    db = tmp_path / "pipeline.sqlite"
    row_with(Queue(db), "Q1", [own(10)])
    assert cli.main(["--db", str(db), "--domain", "music", "research", "todo"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == ["Q1  Q1  thin dossier (10 chars)", "research todo: 1 works"]


# ---- review fixes ----

@pytest.mark.parametrize("change", [
    lambda d: d.update(lyrics="abc"),
    lambda d: d.update(lyrics=["a"]),
    lambda d: d.update(commentaries=["x"]),
    lambda d: d["lyrics"].update(lines=5),
    lambda d: d["lyrics"].update(lines=[5]),
    lambda d: d["lyrics"].update(lines="abcd"),
    lambda d: d["lyrics"].update(lines={"a": 1}),
    lambda d: d["lyrics"].update(lines=[" "]),
    lambda d: d["commentaries"][0].update(quote=5),
    lambda d: d["commentaries"][0].update(quote=["a b"]),
    lambda d: d["commentaries"][0].update(summary=5),
])
def test_an_odd_typed_value_is_refused_as_a_research_error(tmp_path, change):
    data = valid()
    change(data)
    assert problems(data, "Q1")
    write(tmp_path, data)
    with pytest.raises(ResearchError, match="Q1.json"):
        load(tmp_path, "Q1")


def test_an_odd_typed_file_never_stops_stage_4_or_check(tmp_path, monkeypatch, capsys):
    bad = valid()
    bad["lyrics"] = "abc"
    assert stage4(tmp_path, monkeypatch, file=json.dumps(bad)) == ("pass", WIKI)
    assert "Q1.json" in capsys.readouterr().err
    assert research.check(tmp_path / "research")[0] == 0


def test_the_languages_keep_the_domain_rule_and_add_the_new_notes(tmp_path, monkeypatch):
    wiki = {"notes": [{"lang": "it", "url": "w", "heading": "Lead", "text": "t"},
                      {"lang": "en", "url": "wd", "heading": "Wikidata", "text": "facts"}],
            "languages": {"it": 1}}
    data = valid()
    data["commentaries"][0]["lang"] = "en"
    _, out = stage4(tmp_path, monkeypatch, data=wiki, file=json.dumps(data))
    assert out["languages"] == {"it": 2, "en": 1}
    from pipeline import stages
    assert stages._first_wiki(out["languages"]) == "it"


def test_a_critical_commentary_is_read_but_never_evidence():
    data = valid()
    data["commentaries"][0]["stance"] = "critical"
    assert notes(data)[1]["evidence"] is False and "evidence" not in notes(data)[0]
    data["commentaries"][0]["stance"] = "positive"
    assert "evidence" not in notes(data)[1]


# ---- CodeRabbit round 1 ----

@pytest.mark.parametrize("change", [
    lambda d: d.update(lyrics=[]),
    lambda d: d.update(commentaries={}),
    lambda d: d["lyrics"].update(summary="x" * (research.MAX_SUMMARY + 1)),
    lambda d: d["commentaries"][0].update(summary="x" * (research.MAX_SUMMARY + 1)),
    lambda d: d.update(commentaries=d["commentaries"] * (research.MAX_COMMENTARIES + 1)),
])
def test_a_wrongly_typed_section_or_an_oversized_file_is_refused(change):
    data = valid()
    change(data)
    assert problems(data, "Q1")


def test_omitted_sections_and_an_empty_commentary_list_stay_valid():
    data = valid(commentaries=[])
    assert problems(data, "Q1") == []
    del data["commentaries"]
    assert problems(data, "Q1") == []


def test_an_empty_lyrics_object_is_refused():
    found = problems(valid(lyrics={}), "Q1")
    assert {"lyrics: no summary", "lyrics: no url", "lyrics: no lang"} <= set(found)


def largest(**over):
    """Accepted research as large as the limits allow."""
    words = " ".join(["word"] * research.MAX_WORDS)
    c = {"source": "S" * 60, "title": "T" * 60, "url": "https://example.org/c", "lang": "en",
         "summary": "x" * research.MAX_SUMMARY, "quote": words, "stance": "mixed"}
    data = valid(lyrics={"summary": "y" * research.MAX_SUMMARY, "url": "https://example.org/l", "lang": "it",
                         "lines": [words] * research.MAX_LINES},
                 commentaries=[dict(c) for _ in range(research.MAX_COMMENTARIES)])
    data.update(over)
    return data


def test_accepted_research_lands_whole_in_the_first_part_before_long_press():
    from pipeline import stages
    data = largest()
    assert problems(data, "Q1") == []
    mine = research.notes(data)
    press = [{"lang": "en", "url": f"http://press/{i}", "heading": "Press", "label": "Press", "text": "p" * 15_000}
             for i in range(3)]
    first = stages._parts(mine + press)[0]
    assert first[:len(mine)] == mine


def test_research_whose_rendered_block_would_not_fit_is_refused():
    data = valid()
    data["lyrics"]["lines"] = ["x" * 20_001]  # one word, so within the word limit
    assert any("research block over" in p for p in problems(data, "Q1"))
    long_source = largest()
    for c in long_source["commentaries"]:
        c["source"] = "S" * 2_000
    assert any("research block over" in p for p in problems(long_source, "Q1"))


def test_todo_keeps_a_curated_work_and_leaves_an_author_skip(tmp_path):
    q = Queue(":memory:")
    row_with(q, "Q1", [own(10)])
    q.set_outcome("Q1", 3, "pass", {"skipped": "curated list"})
    row_with(q, "Q2", [own(10)])
    q.set_outcome("Q2", 5, "drop", {"reason": "poison", "skipped": True})
    assert reasons(q, tmp_path) == [("Q1", "thin dossier (10 chars)")]
