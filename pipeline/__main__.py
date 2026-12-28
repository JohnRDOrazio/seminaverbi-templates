"""python -m pipeline <command> [--db PATH] [--domain film]

Stages: 0 candidates, 1 covered, 2 triage, 3 quick, 4 dossier, 5 adjudicate, 6 publish (see the README).
Commands that write to the wiki (publish, run --publish, votes) log in as the editor bot with
SV_EDITOR_USER / SV_EDITOR_PASSWORD (run --publish logs in before any stage); the Jev client is only made
for quick, adjudicate and calibrate. `skip QID --reason TEXT` drops a row that breaks a stage;
`release-benchmark QID [QID ...]` turns held-back benchmark rows into candidates.

`press discover|filter|link|route|enrich|run [--dry-run]` runs the Catholic-press source (pipeline/press/): filter
and link ask Jev (TYPESAFE_API_KEY), enrich and run write the enrichment page as the editor bot; `--dry-run` writes
neither the candidates queue nor the wiki. `press outlets` lists what each outlet has given and those that refuse us or were removed;
`press reinstate OUTLET` puts a removed one back.
"""
import argparse
import inspect
import os
import sqlite3
import sys

from typesafe_sdk import TypeSafeError

from pipeline import calibration, guard, load_config, research, stages
from pipeline.domains import DOMAINS, hold_benchmarks
from pipeline.domains.common import domain_config
from pipeline.publish import approved_report, display_name, publish, sync_votes
from pipeline.press.fetch import load_press_config
from pipeline.press import stages as press_stages
from pipeline.press.enrich import ENRICH_TITLE, enrichment, publish_enrichment
from pipeline.press.notes import press_notes
from pipeline.press.route import reconcile, release_waiting, route
from pipeline.press import report
from pipeline.press import store as press_store
from pipeline.press.store import PressStore
from pipeline.queue import Queue
from sync import categories
from sync.wiki import SyncError, WikiClient, repo_client

DEFAULT_DB = "data/pipeline.sqlite"
LANGS = stages.LANGS


class CliError(Exception):
    pass


# ---- services (replaced in tests) ----

def _sparql():
    from pipeline.sources import Sparql
    return Sparql()


def _wikidata():
    from sync.wikidata import WikidataClient
    return WikidataClient()


def _wikipedia(lang, project="wikipedia"):
    from pipeline.sources import Wikipedia
    return Wikipedia(lang, project=project)


def _wikis() -> dict:
    return {lang: WikiClient(lang) for lang in LANGS}


def _repo(wikis: dict) -> WikiClient:
    return repo_client(wikis, WikiClient)


def _judge(queue):
    from pipeline.judge import Judge
    from tools import jev
    return Judge(jev.make_client(), queue, data=_tree())


def _tree():
    from pipeline.judge import ROOT
    return categories.load(ROOT)


def _login_editor() -> WikiClient:
    try:
        user, password = os.environ["SV_EDITOR_USER"], os.environ["SV_EDITOR_PASSWORD"]
    except KeyError as exc:
        raise CliError(f"{exc.args[0]} is not set; this command writes to the wiki and needs the editor bot "
                       "(run it through ~/.config/seminaverbi/runeditor.py)") from None
    en = WikiClient("en")  # pages only: proposals and the press lists are on the English wiki
    en.login(user, password)
    return en


def _editor() -> WikiClient:
    return _login_editor()


def _press_client(pcfg: dict, store):
    import requests
    from pipeline.press.fetch import PoliteClient
    return PoliteClient(requests.Session(), pcfg["user_agent"], pcfg["delay_seconds"], store)


def _press_judge(queue):
    from pipeline.press.judge import PressJudge
    from tools import jev
    return PressJudge(jev.make_client(), queue)


# ---- commands ----

def _show(label: str, counts: dict) -> None:
    print(f"{label}: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "nothing pending"))


def _triage_stage(domain, cfg):
    def fn(row):
        reason = None if row.calibration else guard.excluded(row.qid, cfg)
        if reason:  # the author's never-propose list, before any domain rule
            return "drop", {"reason": f"never propose: {reason}"}
        outcome, reason = domain.triage(row, cfg)
        return outcome, {"reason": reason}
    return fn


def _stage_functions(domain, queue, cfg) -> dict:
    """Stages 1-5 as run_stage callables; the Jev client and the wikis are made when first needed."""
    lazy: dict = {}
    cfg = domain_config(cfg, getattr(domain, "__name__", "").rsplit(".", 1)[-1])  # idempotent; direct callers too

    def wikis():
        return lazy.setdefault("wikis", _wikis())

    def repo():
        if "repo" not in lazy:
            lazy["repo"] = _repo(wikis())
        return lazy["repo"]

    def judge():
        return lazy.setdefault("judge", _judge(queue))

    def wiki_for(lang, project="wikipedia"):
        return _wikipedia(lang, project)

    def _press(row) -> list[dict]:
        store = PressStore.of(queue)
        if not store.mentions(qid=row.qid):
            return []
        if "outlets" not in lazy:
            try:
                lazy["outlets"] = {o["id"]: o["name"] for o in load_press_config()["outlets"]}
            except (OSError, ValueError, KeyError):
                lazy["outlets"] = {}
        return press_notes(store, row.qid, lazy["outlets"])

    def _research(row) -> list[dict]:
        path = getattr(queue, "path", ":memory:")
        if str(path) == ":memory:":
            return []
        directory = research.research_dir(path)
        try:
            found = research.load(directory, row.qid)
            return research.notes(found) if found else []
        except Exception as exc:  # noqa: BLE001 - reported; the row goes on without its research
            where = str(exc) if isinstance(exc, research.ResearchError) else f"{directory / row.qid}.json: {exc!r}"
            print(f"research: {where}", file=sys.stderr)
            return []

    def dossier(row):
        outcome, data = domain.dossier_stage(row, cfg, wiki_for, lazy.setdefault("wikidata", _wikidata()))
        notes = _research(row) + _press(row)  # research first (it fits whole in the first part), then the press
        if not notes:
            return outcome, data
        if outcome == "drop" and data.get("reason") == "empty dossier":  # press-only work: the press is its dossier
            data = {k: v for k, v in data.items() if k != "reason"}
            outcome = "pass"
        elif outcome == "drop":
            return outcome, data
        data["notes"] = notes + data.get("notes", [])
        languages = dict(data.get("languages") or {})  # the domain's own counts (its rule), plus the new notes
        for n in notes:
            languages[n["lang"]] = languages.get(n["lang"], 0) + 1
        data["languages"] = languages
        return outcome, data

    return {
        1: lambda row: (getattr(domain, "covered", None) or stages.covered)(row, repo(), wikis()),
        2: _triage_stage(domain, cfg),
        3: lambda row: stages.quick(row, judge(), wiki_for),
        4: dossier,
        5: lambda row: stages.adjudicate(row, judge(), _tree()),
    }


NAMES = {1: "covered", 2: "triage", 3: "quick", 4: "dossier", 5: "adjudicate"}


def _require(args, *functions: str) -> None:
    """Refuse a command whose domain module lacks a function it ends up calling, before any of its work is done."""
    missing = [f for f in functions if not hasattr(DOMAINS[args.domain], f)]
    if missing:
        raise CliError(f"the {args.domain} domain has no {', '.join(missing)} yet: {args.command} is not possible")


def cmd_candidates(args, queue, cfg):
    domain = DOMAINS[args.domain]
    extra = {}
    if getattr(domain, "covered", None) and "covered" in inspect.signature(domain.candidates).parameters:
        lazy: dict = {}

        def covered(row):  # stage 1 for an open whole that gains parts; the wikis are made when first needed
            wikis = lazy.setdefault("wikis", _wikis())
            if "repo" not in lazy:
                lazy["repo"] = _repo(wikis)
            return domain.covered(row, lazy["repo"], wikis)
        extra["covered"] = covered
    added = domain.candidates(queue, _sparql(), _wikipedia("en"), cfg, _wikidata(), **extra)
    print(f"candidates: {added} added")
    press = PressStore.of(queue)
    waiting = f"waiting:{args.domain}"
    if not any(m.domain == waiting for m in press.mentions(route="waiting")):
        return
    wikis = _wikis()
    released = release_waiting(press, queue, args.domain, _repo(wikis), wikis, _wikidata(), _sparql())
    hold_benchmarks(queue, cfg)
    if released:
        print(f"candidates: press mentions released from waiting: {released.get('candidate', 0)} as candidates, "
              f"{released.get('enrichment', 0)} to the enrichment list")


def _limit(stage: int, cfg) -> int | None:
    """At most max_new_per_run rows enter stage 3 (the first Jev stage) per command."""
    return cfg["max_new_per_run"] if stage == 3 else None


def _before_triage(domain, queue, cfg) -> None:
    """The domain's `before_triage(queue, sparql, cfg)`, if it has one: run right before stage 2, after every row
    the candidates command and the press could add, so a rule it records holds whatever source added the row; and
    before publish, so it also holds for a pass made before the rule."""
    hook = getattr(domain, "before_triage", None)
    if hook is not None:
        hook(queue, _sparql(), cfg)


def cmd_stage(args, queue, cfg):
    stage = next(n for n, name in NAMES.items() if name == args.command)
    if stage == 4:
        _require(args, "dossier_stage")
    hold_benchmarks(queue, cfg)
    if stage == 2:
        _before_triage(DOMAINS[args.domain], queue, cfg)
    fn = _stage_functions(DOMAINS[args.domain], queue, cfg)[stage]
    _show(args.command, stages.run_stage(queue, stage, fn, limit=_limit(stage, cfg), domain=args.domain))


def cmd_publish(args, queue, cfg, editor=None):
    editor = editor or _editor()
    hold_benchmarks(queue, cfg)
    _before_triage(DOMAINS[args.domain], queue, cfg)  # the rule also holds for passes made before it existed
    print(f"publish: {publish(queue, editor, cfg, domain=args.domain)} pages written")


def cmd_run(args, queue, cfg):
    _require(args, "dossier_stage")
    editor = _editor() if args.publish else None  # missing credentials fail before any stage runs
    cmd_candidates(args, queue, cfg)
    hold_benchmarks(queue, cfg)
    fns = _stage_functions(DOMAINS[args.domain], queue, cfg)
    for stage in (1, 2, 3, 4, 5):
        if stage == 2:
            _before_triage(DOMAINS[args.domain], queue, cfg)
        _show(NAMES[stage], stages.run_stage(queue, stage, fns[stage], limit=_limit(stage, cfg),
                                             domain=args.domain))
    if args.publish:
        cmd_publish(args, queue, cfg, editor)


def cmd_calibrate(args, queue, cfg):
    _require(args, "dossier_stage", "add_calibration", "calibration_qids")
    domain = DOMAINS[args.domain]
    wikis = _wikis()
    qids, unmapped = domain.calibration_qids(wikis, _wikidata(), _tree())
    print(f"calibration: {domain.add_calibration(queue, _sparql(), qids)} rows added")
    fns = _stage_functions(domain, queue, cfg)
    for stage in (1, 2, 3, 4, 5):
        _show(NAMES[stage], stages.run_stage(queue, stage, fns[stage], only=lambda r: r.calibration,
                                             domain=args.domain))
    print(calibration.report(queue, wikis, tree=_tree(), unmapped=unmapped, domain=args.domain))


def cmd_skip(args, queue, cfg):
    """Drop a row that breaks a stage (a poison row) at its next stage without an outcome."""
    row = queue.row(args.qid)
    if row is None:
        raise CliError(f"{args.qid} is not in the queue")
    stage = next((n for n in NAMES if n not in row.outcomes), None)
    if stage is None:
        raise CliError(f"{args.qid} has an outcome at every stage; use redo, or decline its proposal page")
    queue.set_outcome(row.qid, stage, "drop", {"reason": args.reason, "skipped": True})
    print(f"skip: {row.qid} dropped at stage {stage} ({NAMES[stage]})")


def cmd_votes(args, queue, cfg):
    result = sync_votes(queue, _editor(), cfg)
    print(f"votes: approved {len(result['approved'])}, declined {len(result['declined'])}")


def cmd_approved(args, queue, cfg):
    print(approved_report(queue) or "nothing approved")


def cmd_redo(args, queue, cfg):
    """Clear stages `stage`+ of one row (--qid) or of the rows of --domain (film by default): never of the other
    domains."""
    n = queue.redo(args.stage, args.qid, domain=args.domain)
    print(f"redo: stages {args.stage}+ cleared for " + (args.qid or f"the {args.domain} rows") + f" ({n} outcomes)")


PRESS_ACTIONS = ("discover", "filter", "link", "route", "enrich", "run", "outlets", "reinstate")


def _counts(counts: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none"


def _since(r: dict) -> str:
    """How long an outlet has refused us, as PressStore.refusals has it."""
    if not r["days"]:
        return ""
    return f"; refused every day it was read since {r['since']}, {r['days']} day{'s' if r['days'] > 1 else ''}"


def _removed(store) -> None:
    print("press removed: " + (", ".join(
        f"{o} (on {r['on']}; refused since {r['since']}: {r['reason']}; `press reinstate {o}` puts it back)"
        for o, r in store.removed().items()) or "none"))


def _refused(client, store) -> None:
    """The outlets nothing was asked of, or that refused us, in this run; then the removed ones."""
    known, gone = store.refusals(), store.removed()
    lines = [f"{o} ({why}{_since(known[o]) if o in known and why == known[o]['reason'] else ''})"
             for o, why in sorted(client.refused.items()) if o not in gone]
    print("press refused: " + (", ".join(lines) or "none"))
    _removed(store)


def _press_outlets(store, queue, outlets) -> None:
    """`press outlets`: what each outlet has given, then those that refuse us, since when, and the removed ones; nothing
    is asked of them."""
    print("press outlets:\n" + "\n".join(report.lines(store, queue, outlets)))
    today, known = store.refused_today(), store.refusals()
    now = [f"{o} ({why}{_since(known[o]) if o in known else ''})" for o, why in today.items() if o not in store.removed()]
    print(f"press refused today ({press_store.utc_today()} UTC): " + (", ".join(now) or "none"))
    before = [f"{o} (on {r['on']}: {r['reason']}{_since(r)})" for o, r in known.items() if o not in today]
    print("press refused last time read: " + (", ".join(before) or "none"))
    _removed(store)


def _press_reinstate(store, outlet: str) -> None:
    if not store.reinstate(outlet):
        raise CliError(f"{outlet} is not a removed outlet, nothing changed")
    print(f"press reinstated: {outlet}" + (" (it refused us today: read again from tomorrow, UTC)"
                                           if outlet in store.refused_today() else ""))


def cmd_press(args, queue, cfg):
    """The press stages; `run` = discover, filter, link, route, enrich. `--dry-run`: discover into a throwaway
    store and list the URLs; route (and run) only print each mention's would-be route; enrich prints the page."""
    action, dry = args.action, args.dry_run
    if action == "outlets":
        return _press_outlets(PressStore.of(queue), queue, load_press_config()["outlets"])
    if action == "reinstate":
        return _press_reinstate(PressStore.of(queue), args.outlet)
    pcfg = load_press_config()
    if action in ("filter", "link", "run") and not os.environ.get("TYPESAFE_API_KEY"):
        raise CliError("TYPESAFE_API_KEY is not set; press filter and link ask Jev")
    editor = _login_editor() if action in ("enrich", "run") and not dry else None  # before any stage runs
    kept = store = PressStore.of(queue)
    outlets = {o["id"]: o["name"] for o in pcfg["outlets"]}
    client = None
    if action in ("discover", "filter", "link", "run"):
        if action == "discover" and dry:  # a throwaway store: no articles, feed caches or refusals kept
            store = PressStore(sqlite3.connect(":memory:"))
            store.copy_refusals(kept)
        client = _press_client(pcfg, store)
    pages = press_stages.Pages(client, pcfg["outlets"]) if client is not None else None
    judge = _press_judge(queue) if action in ("filter", "link", "run") else None
    lazy: dict = {}

    def wikidata():
        return lazy.setdefault("wikidata", _wikidata())

    def wikis():
        return lazy.setdefault("wikis", _wikis())

    def repo():
        if "repo" not in lazy:
            lazy["repo"] = _repo(wikis())
        return lazy["repo"]

    if action in ("discover", "run"):
        print("press discover: " + _counts(press_stages.run_discover(store, client, pcfg)))
        if action == "discover" and dry:
            for oid in outlets:
                for art in store.articles("found", outlet=oid):
                    print(f"  {oid} {art.lang} {art.url}")
    if action in ("filter", "run"):
        print("press filter: " + _counts(press_stages.run_filter(store, pages, judge, pcfg)))
    if action in ("link", "run"):
        print("press link: " + _counts(press_stages.run_link(store, pages, judge, wikidata(), _sparql(), pcfg)))
    if action in ("filter", "link") and not dry:  # route does it too
        reconcile(store, queue)
    if action in ("route", "run"):
        if dry:
            print("\n".join(press_stages.preview(store, repo(), wikis(), wikidata(), _sparql(), queue)))
        else:
            print("press route: " + _counts(route(store, queue, repo(), wikis(), wikidata(), _sparql())))
            hold_benchmarks(queue, cfg)
    if action in ("enrich", "run") and not dry:
        titles = press_stages.titles(store, repo(), wikidata())
        written = publish_enrichment(store, editor, outlets, titles)
        print("press enrich: " + ("page written" if written else "page unchanged"))
    elif action == "enrich":
        current = wikis()["en"].revision(ENRICH_TITLE)
        print(enrichment(store, outlets, current[1] if current else None,
                         press_stages.titles(store, repo(), wikidata())))
    if client is not None:
        _refused(client, kept)
    if action == "run" and not dry:
        print(report.marked(store, queue, pcfg["outlets"]))


def cmd_release_benchmark(args, queue, cfg):
    """Release benchmark rows one QID at a time; any QID that is not a benchmark row changes nothing."""
    refused = False
    for qid in args.qids:
        reason = guard.excluded(qid, cfg)
        if reason:
            print(f"{qid} is on the never-propose list ({reason}), nothing changed")
            refused = True
        elif queue.release_calibration(qid):
            print(f"released {qid}")
        else:
            print(f"{qid} is not a benchmark row, nothing changed")
            refused = True
    return 1 if refused else 0


def cmd_research(args, queue, cfg):
    """List the works worth researching (todo), or validate every research file (check)."""
    directory = research.research_dir(args.db)
    if args.action == "check":
        good, bad = research.check(directory)
        for problem in bad:
            print(problem)
        print(f"research check: {good} files valid" + (f", {len(bad)} refused" if bad else ""))
        return 1 if bad else 0
    found = research.todo(queue, args.domain, directory, calibration=args.calibration)
    for row, why in found:
        print(f"{row.qid}  {display_name(row)}  {why}")
    print(f"research todo: {len(found)} works")
    return 0


def cmd_screen(args, queue, cfg):
    """Ask the sacred question of the domain's rows already past stage 5 (open proposals included) and list the
    ones held for the author. Nothing published is withdrawn."""
    flagged = stages.screen(queue, _judge(queue), domain=args.domain)
    for row in flagged:
        result = row.data[5]
        print(f"{row.qid}\t{display_name(row)}\tsacred {result['sacred']:.2f}\t"
              f"{row.outcomes.get(5)}\t{row.status or '-'}\t{row.page or '-'}")
    print(f"screen: {len(flagged)} held for the author")


def build_parser() -> argparse.ArgumentParser:
    # the common options are accepted before or after the command
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("--db")
    common.add_argument("--domain", choices=sorted(DOMAINS))
    # no set_defaults here: it would change the shared actions, and the subcommand's default would then
    # overwrite a value given before the command; parse_args fills the defaults afterwards
    parser = argparse.ArgumentParser(prog="python -m pipeline", parents=[common])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("candidates", "covered", "triage", "quick", "dossier", "adjudicate", "publish", "calibrate",
                 "votes", "approved", "screen"):
        sub.add_parser(name, parents=[common])
    run = sub.add_parser("run", parents=[common])
    run.add_argument("--publish", action="store_true")
    redo = sub.add_parser("redo", parents=[common])
    redo.add_argument("stage", type=int)
    redo.add_argument("--qid")
    skip = sub.add_parser("skip", parents=[common])
    skip.add_argument("qid")
    skip.add_argument("--reason", required=True)
    press = sub.add_parser("press", parents=[common])
    press.add_argument("action", choices=PRESS_ACTIONS)
    press.add_argument("outlet", nargs="?", help="the outlet's id (reinstate only)")
    press.add_argument("--dry-run", action="store_true")
    res = sub.add_parser("research", parents=[common])
    res.add_argument("action", choices=("todo", "check"))
    res.add_argument("--calibration", action="store_true", help="todo: every benchmark row without a file")
    release = sub.add_parser("release-benchmark", parents=[common])
    release.add_argument("qids", nargs="+", metavar="QID")
    return parser


DEFAULTS = {"db": DEFAULT_DB, "domain": "film"}


def parse_args(argv=None, parser=None) -> argparse.Namespace:
    """The arguments, the common options defaulted after parsing (given before or after the command)."""
    args = (parser or build_parser()).parse_args(argv)
    for name, value in DEFAULTS.items():
        if not hasattr(args, name):
            setattr(args, name, value)
    return args


COMMANDS = {"candidates": cmd_candidates, "publish": cmd_publish, "run": cmd_run, "calibrate": cmd_calibrate,
            "votes": cmd_votes, "approved": cmd_approved, "redo": cmd_redo, "skip": cmd_skip, "press": cmd_press,
            "release-benchmark": cmd_release_benchmark, "screen": cmd_screen, "research": cmd_research,
            **{n: cmd_stage for n in NAMES.values()}}


def main(argv=None) -> int:
    parser = build_parser()
    args = parse_args(argv, parser)
    if args.command == "redo" and args.stage < 1:
        parser.error("redo 0 is refused: stage 0 holds the data the later stages need; run candidates again instead")
    if args.command == "press" and (args.action == "reinstate") != (args.outlet is not None):
        parser.error("press reinstate takes an outlet's id, the other press actions none")
    cfg = domain_config(load_config(), args.domain)  # the domain's own sitelink floor, for every command
    try:
        return COMMANDS[args.command](args, Queue(args.db), cfg) or 0
    except (CliError, SyncError, TypeSafeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
