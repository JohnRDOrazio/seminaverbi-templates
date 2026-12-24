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
