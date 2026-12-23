import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

from .analysis import Finding, Graphs, Use, analyze
from .config import Config
from .parser import Parsed, parse
from .paths import basename, dirname
from .project import Project
from .resolver import Resolver, bind_entries

# A process pool costs more than it saves for fewer files.
PARALLEL = 400
UNKNOWN_FILE = "Start a new session when the file inventory or configuration changes."


@dataclass
class CacheEntry:
    key: str
    parsed: Parsed


@dataclass
class Report:
    files: int
    imports: int
    local: int
    external: int
    unresolved: int
    projects: list[dict]
    concentration: list[dict]
    findings: list[Finding] = field(default_factory=list)

    def dump(self) -> dict:
        return {**vars(self), "findings": [f.dump() for f in self.findings]}


def signature(path: str) -> str:
    s = os.stat(path)
    return f"{s.st_mtime_ns}-{s.st_ctime_ns}-{s.st_ino}-{s.st_size}"


def read(path: str) -> CacheEntry:
    # The signature comes first. A write during the read then makes the entry
    # stale instead of wrong.
    key = signature(path)
    with open(path, "rb") as f:
        source = f.read()
    return CacheEntry(key, parse(source, basename(path) == "__init__.py"))


class Session:
    def __init__(
        self,
        root: str,
        cfg: Config,
        cache: dict[str, CacheEntry] | None = None,
        checkout: str | None = None,
    ):
        self.root = os.path.realpath(root)
        self.project = Project(self.root, cfg, checkout=checkout)
        self.entries: dict[str, CacheEntry] = {}
        cache = cache or {}
        stale = []
        for f in self.project.files:
            entry = cache.get(f)
            if entry and entry.key == signature(self._path(f)):
                self.entries[f] = entry
            else:
                stale.append(f)
        self.entries.update(self._read(stale))
        self._link()

    def _path(self, file: str) -> str:
        return os.path.join(self.root, file)

    def _read(self, files: list[str]) -> dict[str, CacheEntry]:
        paths = [self._path(f) for f in files]
        if len(files) < PARALLEL:
            return dict(zip(files, map(read, paths), strict=True))
        with ProcessPoolExecutor() as pool:
            return dict(zip(files, pool.map(read, paths, chunksize=32), strict=True))

    def _link(self):
        sources = {f: e.parsed for f, e in self.entries.items()}
        self.resolver = Resolver(self.project, sources)
        self.project.entries.clear()
        bind_entries(self.project, self.resolver)
        self.graphs = graphs(self.resolver, sources)

    def update(self, paths: list[str]):
        files = [f for f in paths if f in self.entries]
        if len(files) != len(paths):
            raise ValueError(UNKNOWN_FILE)
        # The session changes only after all reads pass.
        self.entries.update(self._read(files))
        self._link()

    def check(self) -> list[Finding]:
        return analyze(self.project, self.graphs)

    def report(self, project: Project | None = None, graphs: Graphs | None = None) -> Report:
        """The report of this session, or of a tree that a plan simulates."""
        p, g = project or self.project, graphs or self.graphs
        edges = g.edges
        consumers: dict[str, set[str]] = defaultdict(set)
        for e in edges:
            if e.target:
                consumers[e.target].add(e.source)
        concentration = [
            {
                "target": target,
                "consumers": len(users),
                "branches": len({dirname(u) for u in users}),
            }
            for target, users in consumers.items()
        ]
        concentration.sort(key=lambda c: (-c["consumers"], c["target"]))
        return Report(
            files=len(p.files),
            imports=sum(len(e.parsed.requests) for e in self.entries.values()),
            local=sum(e.target is not None for e in edges),
            external=sum(e.external for e in edges),
            unresolved=sum(e.target is None and not e.external for e in edges),
            projects=[
                {"dir": w.dir, "name": w.name, "role": w.role}
                for w in p.workspaces.values()
                if w.declared or w.dir == "."
            ],
            concentration=concentration[:50],
            findings=analyze(p, g),
        )


def graphs(resolver: Resolver, sources: dict[str, Parsed]) -> Graphs:
    out = Graphs()
    for file, parsed in sorted(sources.items()):
        if parsed.script:
            out.scripts.add(file)
        if parsed.issue:
            i = parsed.issue
            message = f"Cannot parse the file. {i.message}."
            out.issues.append(Finding("parse", file, message, i.line, i.column))
        texts = [("text", t, line, column) for t, line, column in parsed.mentions]
        for r in parsed.requests:
            if r.kind == "patch":
                texts.append(("patch", r.module, r.line, r.column))
            else:
                out.edges.extend(resolver.edges(file, r))
        for kind, text, line, column in texts:
            target = resolver.named(file, text)
            if target and target != file:
                out.uses.append(Use(file, target, line, column, text, kind))
    return out
