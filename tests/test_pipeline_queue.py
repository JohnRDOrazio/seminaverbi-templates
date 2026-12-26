import pytest

from pipeline import load_config
from pipeline.queue import Queue


@pytest.fixture
def q():
    return Queue(":memory:")


def test_add_is_idempotent_and_merges_sources(q):
    assert q.add("Q1", "film", "vatican", {"en": "A"}, {"enwiki": "A"}) is True
    assert q.add("Q1", "film", "facet", {}, {}) is False
    assert q.pending(1)[0].sources == ["vatican", "facet"]


def test_pending_follows_outcomes(q):
    q.add("Q1", "film", "s", {}, {}); q.add("Q2", "film", "s", {}, {})
    q.set_outcome("Q1", 1, "pass"); q.set_outcome("Q2", 1, "drop")
    assert [r.qid for r in q.pending(2)] == ["Q1"]
    assert q.pending(1) == []


def test_redo_clears_the_stage_and_later(q):
    q.add("Q1", "film", "s", {}, {})
    for s in (1, 2, 3): q.set_outcome("Q1", s, "pass")
    q.redo(2, "Q1")
    assert [r.qid for r in q.pending(2)] == ["Q1"] and q.pending(3) == []


def test_jev_cache_survives_reopen(tmp_path):
    q = Queue(tmp_path / "p.sqlite"); q.add("Q1", "film", "s", {}, {})
    q.jev_put("Q1", "h1", "question?", {"p": 0.7})
    assert Queue(tmp_path / "p.sqlite").jev_get("Q1", "h1") == {"p": 0.7}


def test_declined_rows_are_never_pending(q):
    q.add("Q1", "film", "s", {}, {}); q.set_status("Q1", "declined", reason="off topic")
    assert q.pending(1) == []


def test_status_page_and_domain_filter_and_data(q):
    q.add("Q1", "film", "s", {}, {}); q.add("Q2", "book", "s", {}, {}, calibration=True)
    q.set_outcome("Q1", 1, "translation", {"n": 2})
    q.set_status("Q1", "approved", page="Film X")
    assert [r.qid for r in q.pending(1, domain="book")] == ["Q2"]
    row = q.by_status("approved")[0]
    assert (row.qid, row.page, row.outcomes, row.data) == ("Q1", "Film X", {1: "translation"}, {1: {"n": 2}})


def test_config_has_the_pipeline_defaults():
    c = load_config()
    assert c["vote_threshold"] == 3 and c["film"]["seeds"]["awards"] == ["Q2503453", "Q23011208"]


def test_stage_zero_data_round_trips_and_merges(q):
    q.add("Q1", "film", "a", {}, {}, data={"count": 3})
    assert q.add("Q1", "film", "b", {}, {}, data={"instance_of": ["Q11424"]}) is False
    row = q.pending(1)[0]
    assert row.data[0] == {"count": 3, "instance_of": ["Q11424"]}
    q.add("Q2", "film", "a", {}, {})
    assert 0 not in q.pending(1)[1].data


def test_repeat_add_with_calibration_sets_the_flag(q):
    q.add("Q1", "film", "facet", {}, {})
    assert q.pending(1)[0].calibration is False
    assert q.add("Q1", "film", "calibration", {}, {}, calibration=True) is False
    assert q.pending(1)[0].calibration is True
    q.add("Q1", "film", "facet", {}, {})  # a later plain add never clears it
    assert q.pending(1)[0].calibration is True


def test_votes_page_and_with_outcome(q):
    q.add("Q1", "film", "s", {}, {}); q.add("Q2", "film", "s", {}, {})
    q.set_votes("Q1", 4); q.set_page("Q1", "Semina Verbi:Article proposals/A")
    q.set_outcome("Q1", 1, "translation", {"have": ["it"]}); q.set_outcome("Q2", 1, "pass")
    r = q.with_outcome(1, "translation")
    assert [(x.qid, x.votes, x.page) for x in r] == [("Q1", 4, "Semina Verbi:Article proposals/A")]


def test_queue_without_votes_column_is_migrated(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "old.sqlite")
    db.execute("CREATE TABLE candidates (qid TEXT PRIMARY KEY, domain TEXT NOT NULL, sources TEXT NOT NULL,"
               " labels TEXT NOT NULL, sitelinks TEXT NOT NULL, calibration INTEGER NOT NULL,"
               " status TEXT, page TEXT, reason TEXT, added_at REAL NOT NULL)")
    db.commit(); db.close()
    q = Queue(tmp_path / "old.sqlite"); q.add("Q1", "film", "s", {}, {}); q.set_votes("Q1", 2)
    assert q.pending(1)[0].votes == 2


def test_becoming_a_calibration_row_clears_its_non_pass_outcomes(tmp_path):
    q = Queue(tmp_path / "q.sqlite")
    q.add("Q1", "film", "facet", {}, {}, data={"count": 3})
    q.set_outcome("Q1", 1, "pass", {})
    q.set_outcome("Q1", 2, "drop", {"reason": "3 sitelinks"})
    q.add("Q2", "film", "facet", {}, {})
    q.set_outcome("Q2", 1, "translation", {"have": ["it"]})
    q.add("Q1", "film", "calibration", {}, {}, calibration=True)
    q.add("Q2", "film", "calibration", {}, {}, calibration=True)
    rows = {r.qid: r for r in q._rows("1=1", ())}
    assert rows["Q1"].outcomes == {0: "pass", 1: "pass"} and rows["Q1"].calibration
    assert rows["Q2"].outcomes == {}
    assert [r.qid for r in q.pending(2)] == ["Q1"] and [r.qid for r in q.pending(1)] == ["Q2"]
    q.set_outcome("Q2", 1, "pass", {}); q.set_outcome("Q2", 2, "drop", {})
    q.add("Q2", "film", "calibration", {}, {}, calibration=True)  # already a calibration row: kept
    assert q._rows("qid=?", ("Q2",))[0].outcomes == {1: "pass", 2: "drop"}


def test_set_domain_moves_a_row_to_another_domain(q):
    q.add("Q1", "literature", "facet", {"en": "Jesus Christ Superstar"}, {})
    q.set_domain("Q1", "music")
    assert q.row("Q1").domain == "music"
    assert [r.qid for r in q.pending(1, domain="literature")] == []


def test_added_at_is_indexed_in_a_new_queue_and_in_one_made_before(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    Queue(path).add("Q1", "film", "x", {}, {})
    old = sqlite3.connect(path)
    old.execute("DROP INDEX IF EXISTS candidates_added_at")
    old.commit()
    q = Queue(path)
    assert [r.qid for r in q.pending(1)] == ["Q1"]
    plan = " ".join(r["detail"] for r in q.db.execute("EXPLAIN QUERY PLAN SELECT MAX(added_at) FROM candidates"))
    assert "SEARCH candidates USING COVERING INDEX candidates_added_at" in plan


def test_redo_of_a_domain_leaves_the_other_domains(q):
    q.add("Q1", "music", "s", {}, {}); q.add("Q2", "art", "s", {}, {})
    for qid in ("Q1", "Q2"):
        for s in (1, 4, 5): q.set_outcome(qid, s, "pass")
    assert q.redo(4, domain="music") == 2
    assert sorted(q.row("Q1").outcomes) == [1] and sorted(q.row("Q2").outcomes) == [1, 4, 5]


def test_redo_needs_a_qid_or_a_domain(q):
    with pytest.raises(ValueError):
        q.redo(1)
