import argparse
import json
import os
import sys

from .apply import Change, Changed, check_moves, move, prepare
from .config import load_config
from .output import PAGE, View, bounded, show, size
from .page import html
from .paths import join, locate
from .plan import Plan, plan
from .session import Session
from .staged import staged
from .store import Store, StoreError
from .watch import watch

USAGE = """colint-py [check|list|explain ID|plan|report|watch] [options]
--root DIR    Project (default cwd)    --config FILE   TOML policy
--out DIR     Reports (.colint-py)     --staged        Check the Git index
--workspace DIR | --path PATH | --rule RULE | --cursor OFFSET | --limit N
--json        Bounded JSON             --all           Explicit full output
--fresh       Skip the parse cache     --help          Show usage
plan --apply  Move the planned files   --dry-run       Show the changes only
Exit status 0 clean, 1 violations, 2 execution error. Filters only change display."""
# The findings that follow the changes need the rest of the page.
CHANGES = 4000
COMMANDS = ("check", "list", "explain", "plan", "report", "watch")


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message: str):
        raise UsageError(f"{message[:1].upper()}{message[1:]}.\n{USAGE}")


def _count(text: str) -> int:
    if not text.isascii() or not text.isdecimal():
        raise argparse.ArgumentTypeError("expected a whole number that is not negative")
    return int(text)


def _options(argv: list[str] | None) -> argparse.Namespace:
    parser = Parser(prog="colint-py", add_help=False, allow_abbrev=False)
    parser.add_argument("words", nargs="*")
    for name in ("root", "config", "out", "workspace", "path", "rule"):
        parser.add_argument("--" + name)
    parser.add_argument("--limit", type=_count, default=10)
    parser.add_argument("--cursor", type=_count, default=0)
    for name in ("staged", "json", "all", "fresh", "apply", "dry-run"):
        parser.add_argument("--" + name, action="store_true")
    parser.add_argument("--help", "-h", action="store_true")
    o = parser.parse_intermixed_args(argv)
    o.command, *words = o.words or ["check"]
    o.id = words.pop(0) if words and o.command == "explain" else None
    if o.help:
        return o
    if o.command not in COMMANDS:
        parser.error("unknown command " + o.command)
    if words:
        parser.error("unexpected argument " + words[0])
    if o.command == "explain" and not o.id:
        parser.error("explain needs the ID of a finding")
    if o.staged and o.command != "check":
        parser.error("--staged works only with check")
    if o.apply and o.command != "plan":
        parser.error("--apply works only with plan")
    if o.dry_run and not o.apply:
        parser.error("--dry-run works only with plan --apply")
    return o


def _lines(change: Change, changed: list[Changed], dry: bool) -> list[str]:
    def place(x) -> str:
        return f"{x.file}:{x.line}" if dry else f"{x.path}:{x.path_line}"

    return [
        *(f"Changed target {c.path}:{c.line} {c}" for c in changed),
        *(f"Move {m.source} → {m.target}" for m in change.moves),
        *(f"Skip {s.move.source} → {s.move.target}. {s.risk}" for s in change.skipped),
        *(f"Edit {place(e)} {e.spec} → {e.next}" for e in change.edits),
        *(f"Review {place(r)} {r.spec}. {r.reason}" for r in change.reviews),
    ]


class Command:
    def __init__(self, o: argparse.Namespace):
        self.o = o
        self.root = os.path.realpath(o.root or ".")
        if not os.path.isdir(self.root):
            raise UsageError(f"The project folder {self.root} does not exist.")
        self.store = Store(self.root, os.path.realpath(o.out or join(self.root, ".colint-py")))
        self.view = View(
            report=self.store.path("report.json"),
            json=o.json,
            all=o.all,
            limit=o.limit,
            cursor=o.cursor,
            rule=o.rule,
            workspace=self._filter(o.workspace),
            path=self._filter(o.path),
            id=o.id,
        )

    def _filter(self, value: str | None) -> str | None:
        """A filter path relative to the root, as the report writes it."""
        if value is None:
            return None
        if os.path.isabs(value):
            value = os.path.relpath(locate(self.root, value), self.root)
        return join(value)

    def run(self) -> int:
        if self.o.command in ("list", "explain"):
            return self._print(self.store.report())
        if self.o.staged:
            return self._staged()
        if self.o.command == "watch":
            watch(self.store.out, self.o.config, self._start, self._check)
        if self.o.apply:
            return self._apply()
        session = self._session()
        if self.o.command == "check":
            return self._check(session)
        return self._plan(session, plan(session))

    def _print(self, report: dict, info: dict | None = None, reserve: int = 0) -> int:
        text = show(self.view, report, info, reserve)
        if text is None:
            raise UsageError("Unknown finding. Run colint-py list to see current IDs.")
        print(text, flush=True)
        return 0

    def _start(self):
        cfg = load_config(self.root, self.o.config)
        cache = {} if self.o.fresh else self.store.cache()
        return Session(self.root, cfg, cache), cfg

    def _session(self) -> Session:
        return self._start()[0]

    def _check(self, session: Session) -> int:
        report = session.report().dump()
        self.store.publish(report, cache=session)
        self._print(report)
        return int(bool(report["findings"]))

    def _staged(self) -> int:
        def check(snapshot: str, config: str | None) -> dict:
            cfg = load_config(snapshot, config)
            return Session(snapshot, cfg, checkout=self.root).report().dump()

        report = staged(self.root, self.o.config, check)
        self.store.publish(report, staged=True)
        self._print(report)
        return int(bool(report["findings"]))

    def _plan(self, session: Session, result: Plan) -> int:
        report, data = result.before.dump(), result.dump()
        pages = [("report.html", html(data, self.root))] if self.o.command == "report" else []
        self.store.publish(report, data, session, pages)
        info = {
            "moves": len(result.moves),
            "updates": len(result.updates),
            "remaining": len(result.after.findings),
            "stable": result.stable,
            "risks": len(result.risks),
            "plan": self.store.path("plan.json"),
        }
        if pages:
            info["page"] = self.store.path("report.html")
        self._print(report, info)
        return int(bool(report["findings"]))

    def _planned(self) -> tuple[Session, Plan]:
        """The saved plan, if the project did not change after it."""
        report, saved = self.store.report("plan"), self.store.load("plan.json", "plan")
        if report["generation"] != saved["generation"]:
            raise StoreError("The plan is older than the report. Run colint-py plan again.")
        session = self._session()
        result = plan(session)
        fresh = result.dump()
        if any(fresh[k] != saved[k] for k in ("moves", "risks")):
            raise StoreError(
                "The files or the policy changed after the plan. Run colint-py plan again."
            )
        return session, result

    def _apply(self) -> int:
        session, result = self._planned()
        change = prepare(session, result.moves, result.risks)
        data = {
            "moves": [m.dump() for m in change.moves],
            "skipped": [s.dump() for s in change.skipped],
            "edits": [e.dump() for e in change.edits],
            "reviews": [r.dump() for r in change.reviews],
        }
        summary = {k: len(v) for k, v in data.items()}
        if self.o.dry_run:
            self._dry(change, summary, data)
            return 0
        move(self.root, change)
        after = self._session()
        changed = check_moves(session, after, change.moves)
        report = after.report().dump()
        data["changed"] = [c.dump() for c in changed]
        self.store.publish(report, cache=after, extra=[("apply.json", data)])
        if not self.o.json:
            self._list(_lines(change, changed, False), f" in {self.store.path('apply.json')}")
        info = {**summary, "changed": len(changed), "apply": self.store.path("apply.json")}
        self._print(report, info, CHANGES)
        return int(bool(changed or report["findings"]))

    def _dry(self, change: Change, summary: dict, data: dict):
        lines = _lines(change, [], True)
        if self.o.json:
            text = json.dumps({**summary, "changes": data})
            if not self.o.all and size(text) > PAGE:
                text = json.dumps({**summary, "truncated": True, "lines": bounded(lines, CHANGES)})
            print(text)
            return
        self._list(lines, ". Use --all")
        print(" ".join(f"{k} {v}" for k, v in summary.items()))
        print("Dry run. colint-py changed no file.")

    def _list(self, lines: list[str], rest: str):
        page = bounded(lines, None if self.o.all else CHANGES)
        for line in page:
            print(line)
        if len(page) < len(lines):
            print(f"{len(lines) - len(page)} more lines{rest}.")


def run(argv: list[str] | None = None) -> int:
    # A path can hold bytes that are not valid UTF-8.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="surrogateescape")
    try:
        o = _options(argv)
        if o.help:
            print(USAGE)
            return 0
        return Command(o).run()
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        # The reader, such as `head`, has all that it needs. Python must not
        # write to the closed pipe again at its exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except Exception as err:
        # Status 1 means findings, so a failure must not end with a traceback.
        text = str(err) or type(err).__name__
        print("colint-py failed. " + text[:2000], file=sys.stderr)
        return 2


def main():
    sys.exit(run())
