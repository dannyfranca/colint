import argparse
import os
import sys

from .config import load_config
from .output import View, show
from .page import html
from .paths import join, locate
from .plan import Plan, plan
from .session import Session
from .staged import staged
from .store import Store
from .watch import watch

USAGE = """colint-py [check|list|explain ID|plan|report|watch] [options]
--root DIR    Project (default cwd)    --config FILE   TOML policy
--out DIR     Reports (.colint-py)     --staged        Check the Git index
--workspace DIR | --path PATH | --rule RULE | --cursor OFFSET | --limit N
--json        Bounded JSON             --all           Explicit full output
--fresh       Skip the parse cache     --help          Show usage
Exit status 0 clean, 1 violations, 2 execution error. Filters only change display."""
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
    for name in ("staged", "json", "all", "fresh"):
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
    return o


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
