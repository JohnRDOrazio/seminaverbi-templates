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
