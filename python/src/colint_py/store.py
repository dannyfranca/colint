import contextlib
import json
import os
import sys
import uuid

from .parser import Parsed
from .session import CacheEntry, Session

# Change this number when the parser reads a file in a different way.
FORMAT = [1, *sys.version_info[:2]]


class StoreError(Exception):
    pass


class Store:
    """The report folder of one project."""

    def __init__(self, root: str, out: str):
        self.root = root
        self.out = out

    def path(self, name: str) -> str:
        return os.path.join(self.out, name)

    def save(self, files: list[tuple[str, object]]):
        # A reader pairs report.json with plan.json, so each file is complete
        # before the first rename, and report.json is the last one.
        os.makedirs(self.out, exist_ok=True)
        pending = [(self.path(n), f"{self.path(n)}.{os.getpid()}.tmp", data) for n, data in files]
        try:
            for _, tmp, data in pending:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with open(fd, "w", encoding="utf-8") as f:
                    f.write(data if isinstance(data, str) else json.dumps(data))
            for path, tmp, _ in pending:
                os.replace(tmp, path)
        finally:
            for _, tmp, _ in pending:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(tmp)

    def publish(
        self,
        report: dict,
        plan: dict | None = None,
        cache: Session | None = None,
        extra: list[tuple[str, object]] = (),
        staged: bool = False,
    ):
        generation = str(uuid.uuid4())
        files = list(extra)
        if plan:
            files.append(("plan.json", {"generation": generation, **plan}))
        if cache:
            entries = {f: [e.key, e.parsed.dump()] for f, e in cache.entries.items()}
            files.append(("cache.json", {"format": FORMAT, "root": self.root, "entries": entries}))
        head = {"generation": generation, "root": self.root, "staged": staged}
        self.save([*files, ("report.json", {**head, **report})])

    def load(self, name: str, command: str) -> dict:
        try:
            with open(self.path(name), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError) as err:
            raise StoreError(f"Cannot read {name}. Run colint-py {command} first.") from err

    def report(self, command: str = "check") -> dict:
        saved = self.load("report.json", command)
        if saved["root"] != self.root:
            raise StoreError("Report belongs to a different root")
        return saved

    def cache(self) -> dict[str, CacheEntry]:
        # A cache that is missing or damaged only makes the next check slower.
        try:
            with open(self.path("cache.json"), encoding="utf-8") as f:
                saved = json.load(f)
            if saved["root"] == self.root and saved["format"] == FORMAT:
                return {f: CacheEntry(k, Parsed.load(p)) for f, (k, p) in saved["entries"].items()}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return {}
