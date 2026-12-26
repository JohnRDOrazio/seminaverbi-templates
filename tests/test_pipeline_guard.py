"""The never-propose list: a listed work is never proposed, whatever source brings it in."""
import json

import pytest

from conftest import ROOT
from pipeline import __main__ as cli
from pipeline import guard
from pipeline.domains import DOMAINS
from pipeline.publish import publish
from pipeline.queue import Queue
from test_pipeline_publish import FakeEn, add

LISTED = {"qid": "Q9", "name": "A desecrating work", "reason": "desecrating"}
CFG = {"never_propose": [LISTED], "sitelink_floor": 0}


def test_config_lists_piss_christ():
    cfg = json.loads((ROOT / "config" / "pipeline.json").read_text(encoding="utf-8"))
    assert guard.excluded("Q2417715", cfg) and "Q2417715" in guard.never_propose(cfg)


def test_an_unlisted_work_is_not_excluded():
    assert guard.excluded("Q1", CFG) is None and guard.excluded("Q1", {}) is None


@pytest.mark.parametrize("name", sorted(DOMAINS))
def test_listed_live_row_is_dropped_at_triage_in_every_domain(name):
    q = Queue(":memory:")
    q.add("Q9", name, "press", {"en": "A desecrating work"}, {"enwiki": "X"}, data={"count": 90})
    outcome, data = cli._triage_stage(DOMAINS[name], CFG)(q.row("Q9"))
    assert outcome == "drop" and data["reason"] == "never propose: desecrating"


def test_listed_calibration_row_still_passes_triage():
    q = Queue(":memory:")
    q.add("Q9", "art", "calibration", {"en": "A desecrating work"}, {}, calibration=True, data={"count": 90})
    assert cli._triage_stage(DOMAINS["art"], CFG)(q.row("Q9"))[0] == "pass"


def test_publish_skips_a_listed_row():
    q = Queue(":memory:")
    add(q, "Q1", "One"); add(q, "Q9", "Listed")
    en = FakeEn()
    publish(q, en, CFG)
    assert [e["title"] for e in en.edits if "Listed" in e["title"]] == []
    assert any(e["title"].endswith("One") for e in en.edits)


def test_release_benchmark_refuses_a_listed_qid(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_config", lambda: CFG)
    path = tmp_path / "q.db"
    queue = Queue(path)
    queue.add("Q9", "art", "calibration", {"en": "A desecrating work"}, {}, calibration=True,
              data={"count": 30, "benchmark": True, "benchmark_kind": "control"})
    assert cli.main(["--domain", "art", "release-benchmark", "Q9", "--db", str(path)]) == 1
    assert "never-propose list" in capsys.readouterr().out
    assert Queue(path).row("Q9").calibration


# --- the author's clearances: a work the author has ruled on is never held by the sacred gate ---

CLEARED = {"sacred_cleared": [{"qid": "Q5", "name": "Doctor Faustus", "note": "a morality play"}],
           "never_propose": [LISTED]}


def test_a_cleared_work_is_published_though_its_score_holds_it():
    q = Queue(":memory:")
    add(q, "Q5", "Faustus")
    q.set_outcome("Q5", 5, "pass", {**q.row("Q5").data[5], "sacred": 0.4, "held": True})
    en = FakeEn()
    publish(q, en, CLEARED)
    assert any(e["title"].endswith("Faustus") for e in en.edits)


def test_critique_needs_the_flag_on_a_clearance_and_loses_to_never_propose():
    cfg = {"sacred_cleared": [{"qid": "Q1", "name": "a", "note": "b", "critique": True},
                              {"qid": "Q2", "name": "c", "note": "d"},
                              {"qid": "Q9", "name": "e", "note": "f", "critique": True}],
           "never_propose": [LISTED]}
    assert [guard.critique(q, cfg) for q in ("Q1", "Q2", "Q9", "Q3")] == [True, False, False, False]


def test_config_marks_the_works_cleared_to_critique():
    cfg = json.loads((ROOT / "config" / "pipeline.json").read_text(encoding="utf-8"))
    marked = {e["qid"] for e in cfg["sacred_cleared"] if guard.critique(e["qid"], cfg)}
    assert marked == {"Q164543", "Q1971", "Q969635", "Q605342"}  # Russell, Imagine, Hallelujah, Sympathy


def test_the_never_propose_list_wins_over_a_clearance():
    cfg = {"sacred_cleared": [{"qid": "Q9", "name": "x", "note": "y"}], "never_propose": [LISTED]}
    assert not guard.cleared("Q9", cfg) and guard.cleared("Q5", CLEARED)


def test_config_rulings_of_2026_12_24():
    cfg = json.loads((ROOT / "config" / "pipeline.json").read_text(encoding="utf-8"))
    assert guard.excluded("Q646031", cfg)  # The Last Temptation of Christ
    assert guard.cleared("Q164543", cfg)  # Why I Am Not a Christian: kept, to critique it
    assert not {e["qid"] for e in cfg["sacred_cleared"]} & set(guard.never_propose(cfg))


def test_a_cleared_row_whose_result_was_cleared_waits_for_screening():
    from pipeline.publish import blocked
    q = Queue(":memory:")
    add(q, "Q5", "Faustus")
    q.set_outcome("Q5", 5, "pass", {k: v for k, v in q.row("Q5").data[5].items() if k not in ("sacred", "held")})
    assert blocked(q.row("Q5"), CLEARED) == "not screened (run screen)"


def test_the_calibration_verdict_honours_a_clearance():
    from pipeline.calibration import _verdict
    q = Queue(":memory:")
    add(q, "Q5", "Faustus", calibration=True)
    q.set_outcome("Q5", 3, "pass", {"p": 0.9})
    result = {**q.row("Q5").data[5], "sacred": 0.9, "held": False}
    assert _verdict(q.row("Q5"), result, 0.25, CLEARED) == "would be proposed"
    assert _verdict(q.row("Q5"), result, 0.25, {}).startswith("would be dropped: desecrating")


def test_the_calibration_verdict_applies_the_never_propose_list():
    from pipeline.calibration import _verdict
    q = Queue(":memory:")
    add(q, "Q5", "Faustus", calibration=True)
    q.set_outcome("Q5", 3, "pass", {"p": 0.9})
    result = {**q.row("Q5").data[5], "sacred": 0.0, "held": False}
    listed = {"never_propose": [{"qid": "Q5", "name": "Faustus", "reason": "desecrating"}]}
    assert _verdict(q.row("Q5"), result, 0.25, listed) == "would be dropped: never propose (desecrating)"
    assert _verdict(q.row("Q5"), result, 0.25, {}) == "would be proposed"


def test_the_report_escapes_a_never_propose_reason():
    from pipeline.calibration import _cell, _verdict
    q = Queue(":memory:")
    add(q, "Q5", "Faustus", calibration=True)
    q.set_outcome("Q5", 3, "pass", {"p": 0.9})
    listed = {"never_propose": [{"qid": "Q5", "name": "Faustus", "reason": "a | b\nc"}]}
    cell = _cell(_verdict(q.row("Q5"), {**q.row("Q5").data[5], "sacred": 0.0}, 0.25, listed))
    assert "\n" not in cell and "a \\| b c" in cell


def test_the_calibration_verdict_proposes_a_work_to_critique_with_no_kept_theme():
    from pipeline.calibration import _verdict
    q = Queue(":memory:")
    add(q, "Q5", "Faustus", calibration=True)
    q.set_outcome("Q5", 3, "pass", {"p": 0.9})
    offered = [{"key": "sin", "p": 0.24, "status": "author", "evidence": {}}]
    result = {"connection": {"choice": "seeds"}, "themes": offered, "sacred": 0.0, "held": False}
    assert _verdict(q.row("Q5"), result, 0.25, CLEARED).startswith("would be dropped: no theme")
    critique = {**result, "stance": "critique"}
    assert _verdict(q.row("Q5"), critique, 0.25, CLEARED) == \
        "would be proposed (to critique: its best themes for the author)"
