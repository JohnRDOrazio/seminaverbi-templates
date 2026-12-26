"""The never-propose list (`never_propose` in config/pipeline.json): works the author has ruled out, for example as
desecrating. A listed work is dropped at triage whatever source brought it in, is never published, and is never
released from a benchmark. Calibration rows still run, so that the list's works stay measurable."""


def never_propose(cfg: dict) -> dict[str, dict]:
    """QID -> its entry (qid, name, reason)."""
    return {e["qid"]: e for e in cfg.get("never_propose", [])}


def excluded(qid: str, cfg: dict) -> str | None:
    """The reason a work is never proposed, or None when it is not listed."""
    entry = never_propose(cfg).get(qid)
    return entry["reason"] if entry else None


def cleared(qid: str, cfg: dict) -> bool:
    """The author has read the work's sacred score and ruled that it may be proposed (`sacred_cleared`): it is never
    held or dropped by the sacred gate. The never-propose list still wins."""
    return any(e["qid"] == qid for e in cfg.get("sacred_cleared", [])) and not excluded(qid, cfg)


def critique(qid: str, cfg: dict) -> bool:
    """The author has cleared the work so that its article critiques it (`"critique": true` on its
    `sacred_cleared` entry): a work against the faith, or one that uses its imagery without faith. Its proposal
    and its article present it as such and answer it with the Gospel."""
    return cleared(qid, cfg) and any(e["qid"] == qid and e.get("critique") for e in cfg.get("sacred_cleared", []))
