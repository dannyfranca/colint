import hashlib
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field

from .config import rule_for
from .cycles import Graph, cycles, link
from .globs import matches
from .manifest import normalized
from .paths import basename, dirname, join
from .project import Project, group
from .resolver import Edge
from .visibility import lowest, misplaced


@dataclass
class Finding:
    rule: str
    file: str
    message: str
    line: int = 1
    column: int = 1
    target: str | None = None
    destination: str | None = None
    consumers: list[str] | None = None
    cycle: list[str] | None = None
    override: dict | None = None
    id: str = ""
    workspace: str = ""

    def dump(self) -> dict:
        return {k: v for k, v in vars(self).items() if v is not None}


@dataclass(frozen=True)
class Use:
    """A string that names a module. It proves a use, but it is not an import."""

    source: str
    target: str
    line: int
    column: int
    text: str
    kind: str = "text"


@dataclass
class Graphs:
    edges: list[Edge] = field(default_factory=list)
    uses: list[Use] = field(default_factory=list)
    issues: list[Finding] = field(default_factory=list)
    scripts: set[str] = field(default_factory=set)


class Diagnostics:
    def __init__(self, project: Project):
        self.p = project
        self.findings: list[Finding] = []
        self.used: set[int] = set()
        self.hidden: set[tuple[int, str]] = set()
        self.ids: dict[str, int] = defaultdict(int)

    def add(self, f: Finding, spec: str | None = None) -> bool:
        state, override = rule_for(f.rule, f.file, self.p.cfg, f.target, spec)
        if state == "off":
            if override is not None:
                self.hidden.add((override, f.rule))
            return False
        if self.exempt(f.rule, f.file, f.target, spec):
            return False
        parts = [f.rule, f.file, f.target or "", f.destination or ""]
        if f.override:
            parts += [f.override["name"] or "\0".join(f.override["files"]), f.override["rule"]]
        key = "\0".join(parts)
        text = f"{key}\0{self.ids[key]}"
        self.ids[key] += 1
        f.id = hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:16]
        f.workspace = self.p.owner(f.file).dir
        self.findings.append(f)
        return True

    def exempt(self, rule: str, file: str, target: str | None, spec: str | None = None) -> bool:
        for index, x in enumerate(self.p.cfg.exceptions):
            if (
                x.rule == rule
                and matches(file, [x.from_])
                and (
                    matches(target or file, [x.to]) or (spec is not None and matches(spec, [x.to]))
                )
            ):
                self.used.add(index)
                return True
        return False

    def edge(self, e: Edge):
        if e.external:
            return
        p, cfg = self.p, self.p.cfg

        def report(rule: str, message: str) -> bool:
            at = Finding(rule, e.source, message, e.line, e.column, e.target or e.spec)
            return self.add(at, e.spec)

        if not e.target:
            report(
                "unresolved",
                f"Cannot find the local module {e.spec}. Correct the import, or add the folder "
                "that holds the module to source-roots.",
            )
            return
        layer, other = group(e.source, cfg.layers), group(e.target, cfg.layers)
        permitted = cfg.layer_imports.get(layer) if layer else None
        if other and layer != other and permitted is not None and other not in permitted:
            report(
                "layer", f"{layer} cannot depend on {other}. Move shared code to a permitted layer."
            )
        source, dest = p.owner(e.source), p.owner(e.target)
        if source is not dest:
            self.crossing(e, report)
        if p.dev(e.target) and not p.dev(e.source):
            report(
                "development-import",
                "Production code imports a test or development file. Move the code that "
                "production needs to a production module.",
            )
        # A generator, not the team, chooses where a generated file lives.
        if source is dest and not p.generated(e.target) and not p.sees(e.source, e.target):
            face = join(dirname(e.target), "__init__.py")
            advice = (
                f"Import from the package {dirname(e.target)}, or move common code to the nearest "
                "common package."
                if face in p.sources and face != e.target
                else "Move common code to the nearest common package."
            )
            report(
                "directory-visibility", "This module is private to a different package. " + advice
            )

    def crossing(self, e: Edge, report):
        p, cfg = self.p, self.p.cfg
        source, dest = p.owner(e.source), p.owner(e.target)
        isolated = dest.role in cfg.applications and report(
            "application-isolation",
            f"Extract reusable code from application {dest.name} into a library.",
        )
        boundary = cfg.boundaries.get(source.role) if source.role else None
        if not isolated and dest.role and boundary is not None and dest.role not in boundary:
            report("layer", f"{source.role} cannot depend on {dest.role}. Check workspace roles.")
        m = source.manifest
        if not m.declares or (m.dynamic and not p.dev(e.source)):
            return
        declared = m.dependencies | (m.development if p.dev(e.source) else set())
        name = dest.manifest.name
        if not name:
            report(
                "dependency",
                f"No project name identifies {dest.dir}, so {source.name} cannot declare it. "
                "Move the code to a project that has a name.",
            )
        elif p.named.get(normalized(name)) is dest and normalized(name) not in declared:
            report("dependency", f"Declare {name} in {source.file} if the boundary permits it.")


def module_graph(edges: list[Edge]) -> Graph:
    graph: Graph = {}
    for e in edges:
        # A type checker reads these imports, but Python does not run them.
        if e.target and not e.typing:
            link(graph, e.source, e.target)
    return graph


def workspace_graph(p: Project, edges: list[Edge]) -> Graph:
    graph: Graph = {}
    for w in p.workspaces.values():
        for name in sorted(w.manifest.dependencies | w.manifest.development):
            dependency = p.named.get(name)
            if dependency and dependency is not w:
                link(graph, w.dir, dependency.dir)
    for e in edges:
        if e.target and p.owner(e.source) is not p.owner(e.target):
            link(graph, p.owner(e.source).dir, p.owner(e.target).dir)
    return graph


def destination(
    p: Project, file: str, consumers: list[str], named: Collection[str] = ()
) -> str | None:
    """The place that the consumers require, or None if the file is well placed.

    A string that names a module, such as an entry in a settings file, never
    starts a move. But a move must not take the module away from that code.
    """
    if not misplaced(file, consumers, p.sees):
        return None
    consumers = sorted({*consumers, *named})
    if not misplaced(file, consumers, p.sees):
        return None
    directory = lowest(consumers)
    # A new top-level module changes what a project installs, so a source root
    # that holds only packages does not get one.
    if directory in p.source_roots(p.owner(file)) and not any(
        dirname(f) == directory and not p.dev(f) and basename(f) != "setup.py" for f in p.files
    ):
        return None
    to = join(directory, basename(file))
    return to if to != file else None


def analyze(p: Project, g: Graphs) -> list[Finding]:
    d = Diagnostics(p)
    used: set[str] = set()
    inbound: dict[str, set[str]] = defaultdict(set)
    for issue in g.issues:
        d.add(issue)

    # A test does not prove that production needs a module.
    def counts(source: str, target: str) -> bool:
        return not p.dev(source) or p.dev(target)

    for e in g.edges:
        d.edge(e)
        if not e.target or not counts(e.source, e.target):
            continue
        used.add(e.target)
        if p.owner(e.source) is p.owner(e.target):
            inbound[e.target].add(e.source)
    named: dict[str, set[str]] = defaultdict(set)
    for u in g.uses:
        if counts(u.source, u.target):
            used.add(u.target)
            if p.owner(u.source) is p.owner(u.target):
                named[u.target].add(u.source)
    for file in p.files:
        if p.fixed(file):
            continue
        consumers = sorted(inbound.get(file, ()))
        if file not in used and file not in g.scripts and not p.tool_entry(file):
            kind = (
                "No file uses this test or development file."
                if p.dev(file)
                else "No production code uses this module."
            )
            d.add(
                Finding("orphan", file, kind + " Check for an entry point or remove unused code.")
            )
        to = destination(p, file, consumers, named[file])
        # Tests can share a module with production, but they cannot pull it out
        # of the place that production gives it.
        production = [c for c in consumers if not p.dev(c)]
        if to and production and len(production) < len(consumers):
            consumers = production
            to = destination(p, file, consumers, [n for n in named[file] if not p.dev(n)])
        if to:
            message = "Place the module in the lowest package that contains all its consumers."
            d.add(Finding("placement", file, message, destination=to, consumers=consumers))
    advice = "Break the cycle by extracting the common dependency."
    for c in cycles(module_graph(g.edges), lambda a, b: d.exempt("cycle", a, b)):
        d.add(Finding("cycle", c[0], advice, target=c[1], cycle=c))

    def manifest(directory: str) -> str:
        return join(directory, "pyproject.toml")

    for c in cycles(
        workspace_graph(p, g.edges), lambda a, b: d.exempt("workspace-cycle", manifest(a), b)
    ):
        d.add(Finding("workspace-cycle", manifest(c[0]), advice, target=c[1], cycle=c))
    stale(d)
    return sorted(d.findings, key=lambda f: (f.file, f.line, f.id))


def stale(d: Diagnostics):
    for i, x in enumerate(d.p.cfg.exceptions):
        if i not in d.used:
            message = f"Remove unused exception for {x.rule} ({x.reason})."
            d.add(Finding("unused-exception", x.from_, message, target=x.to))
    # An override that turns off unused-override can only hide the findings of
    # this rule, so those overrides are judged after all others.
    for last in (False, True):
        for index, o in enumerate(d.p.cfg.overrides):
            for rule, state in o.rules.items():
                if (
                    state != "off"
                    or (rule == "unused-override") is not last
                    or (index, rule) in d.hidden
                ):
                    continue
                name = f" {o.name}" if o.name else ""
                d.add(
                    Finding(
                        "unused-override",
                        o.files[0],
                        f"Remove {rule} from overrides[{index}]{name} ({', '.join(o.files)}). "
                        "It hides no finding.",
                        override={"index": index, "name": o.name, "files": o.files, "rule": rule},
                    )
                )
