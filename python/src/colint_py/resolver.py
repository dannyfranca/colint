import os
import sys
from collections import defaultdict
from dataclasses import dataclass, replace

from .globs import matches
from .manifest import normalized
from .parser import Parsed, Request
from .paths import basename, dirname, inside, join
from .project import Project, Workspace

COMPILED = (".pyi", ".pyx", ".pxd", ".c", ".cc", ".cpp", ".so", ".pyd")


@dataclass(frozen=True)
class Edge:
    source: str
    spec: str
    line: int
    column: int
    target: str | None = None
    workspace: Workspace | None = None
    external: bool = False
    typing: bool = False
    kind: str = "import"


@dataclass(frozen=True)
class Found:
    """The part of a dotted name that names files.

    `file` is None for a folder without `__init__.py`. `depth` counts the parts
    that the search used.
    """

    file: str | None
    directory: str
    depth: int


class Resolver:
    def __init__(self, project: Project, sources: dict[str, Parsed]):
        self.p = project
        self.sources = sources
        self._foreign: dict[str, list[str]] = {}
        self._roots: dict[tuple[str, bool], list[str]] = {}
        self._conftests = {dirname(f) for f in project.sources if basename(f) == "conftest.py"}
        self._faces: dict[str, set[str]] = {}
        self._loose: dict[str, set[str]] | None = None

    def roots(self, file: str) -> list[str]:
        key = (dirname(file), self.p.dev(file))
        found = self._roots.get(key)
        if found is None:
            w = self.p.owner(file)
            settings = self.p.settings(file)
            found = [*self.p.matching(settings.source_roots), *self.p.source_roots(w)]
            found.sort(key=lambda d: not inside(d, w.dir))
            if key[1]:
                # Python and pytest put the folder of a script or a test before
                # the installed packages.
                near, directory = [self.p.basedir(file)], dirname(file)
                while inside(directory, w.dir):
                    if directory in self._conftests:
                        near.append(self.p.basedir(join(directory, "conftest.py")))
                    if directory == ".":
                        break
                    directory = dirname(directory)
                found = near + found
            found = self._roots[key] = list(dict.fromkeys(found))
        return found

    def foreign(self, w: Workspace) -> list[str]:
        """The roots of the other projects. The declared projects come first."""
        found = self._foreign.get(w.dir)
        if found is None:
            declared = w.manifest.dependencies | w.manifest.development
            others = [o for o in self.p.workspaces.values() if o is not w and o.manifest.name]
            others.sort(key=lambda o: normalized(o.name) not in declared)
            found = self._foreign[w.dir] = [r for o in others for r in self.p.source_roots(o)]
        return found

    def find(self, directory: str, parts: list[str]) -> Found:
        """The longest prefix of a dotted name below one directory."""
        file = join(directory, "__init__.py") if directory in self.p.packages else None
        for depth, part in enumerate(parts):
            inner = join(directory, part)
            module = inner + ".py"
            if inner in self.p.packages:
                directory, file = inner, join(inner, "__init__.py")
            elif module in self.p.sources:
                return Found(module, directory, depth + 1)
            elif inner in self.p.folders:
                directory, file = inner, None
            else:
                return Found(file, directory, depth)
        return Found(file, directory, len(parts))

    def _search(self, roots: list[str], parts: list[str]) -> Found | None:
        """The match that Python makes: a regular package hides each folder
        without `__init__.py`, also when the folder comes first in the path."""
        best: Found | None = None
        for root in roots:
            found = self.find(root, parts)
            if not found.depth:
                continue
            top = join(root, parts[0])
            if top in self.p.packages or top + ".py" in self.p.sources:
                return found
            if best is None or (found.file is not None, found.depth) > (
                best.file is not None,
                best.depth,
            ):
                best = found
        return best

    def absolute(self, file: str, name: str) -> Found | None:
        """The local match of an absolute name, or None for an external name."""
        parts = name.split(".")
        if parts[0] in sys.stdlib_module_names or matches(name, self.p.cfg.external):
            return None
        w = self.p.owner(file)
        own = self._search(self.roots(file), parts)
        if own and own.file:
            return own
        foreign = self._search(self.foreign(w), parts)
        if foreign and foreign.file:
            target = self.p.owner(foreign.file)
            declared = normalized(target.name) in (w.manifest.dependencies | w.manifest.development)
            # Two projects can both hold a loose module such as `config`. Only
            # a declared dependency proves which project the import means.
            if declared or (not self._loose_module(foreign.file) and not self.p.dev(foreign.file)):
                return foreign
        if self._declared(w, parts[0]):
            return None
        sibling = self.find(self.p.basedir(file), parts)
        if sibling.depth and sibling.file and sibling.file != file:
            return sibling
        return own

    def _loose_module(self, file: str) -> bool:
        return dirname(file) not in self.p.packages

    def _declared(self, w: Workspace, name: str) -> bool:
        declared = w.manifest.dependencies | w.manifest.development
        return normalized(name) in declared and normalized(name) not in self.p.named

    def elsewhere(self, file: str, name: str) -> bool:
        """Whether a folder outside the source roots holds the module."""
        if self._loose is None:
            self._loose = defaultdict(set)
            for f in self.p.files:
                top = dirname(f) if basename(f) == "__init__.py" else f.removesuffix(".py")
                if dirname(top) not in self.p.packages and top != ".":
                    self._loose[basename(top)].add(dirname(top))
        parts = name.split(".")
        w = self.p.owner(file)
        if parts[0] in sys.stdlib_module_names or matches(name, self.p.cfg.external):
            return False
        if self._declared(w, parts[0]):
            return False
        for root in self._loose.get(parts[0], ()):
            found = self.find(root, parts)
            if (
                found.file
                and found.file != file
                and (self.p.dev(file) or not self.p.dev(found.file))
            ):
                return True
        return False

    def _outside(self, directory: str, parts: list[str]) -> bool:
        """Whether a module exists that the inventory does not list, such as a
        compiled extension or a file that a build creates."""
        path = join(directory, *parts)
        if matches(path + ".py", [g for w in self.p.workspaces.values() for g in _generated(w)]):
            return True
        roots = self.p.source_roots(self.p.owner(path))
        names = [path[len(r) + 1 :] if r != "." else path for r in roots if inside(path, r)]
        if any(matches(n.replace("/", "."), self.p.cfg.external) for n in names):
            return True
        full = os.path.join(self.p.checkout, path)
        return (
            any(path + s in self.p.paths for s in COMPILED)
            or os.path.exists(full + ".py")
            or os.path.exists(os.path.join(full, "__init__.py"))
        )

    def base(self, file: str, level: int) -> str | None:
        """The package that a relative import starts from."""
        directory = dirname(file)
        for _ in range(level - 1):
            if directory == ".":
                return None
            directory = dirname(directory)
        return directory

    def binds(self, source: str, package: str | None, name: str) -> bool:
        """Whether a package gives a name to the importing file.

        `from . import card` in `pay/__init__.py` makes the module `card` a part
        of the public face of `pay`. Inside `pay`, the same name is still the
        module itself.
        """
        parsed = self.sources.get(package) if package else None
        if parsed is None or name not in parsed.bound:
            return False
        return not (inside(source, dirname(package)) and name in self._modules(package))

    def _modules(self, package: str) -> set[str]:
        """The modules that a package imports from itself by name."""
        found = self._faces.get(package)
        if found is None:
            directory, found = dirname(package), set()
            for r in self.sources[package].requests:
                if r.kind != "from":
                    continue
                parts = r.module.split(".") if r.module else []
                if (r.level == 1 and not parts) or (
                    not r.level and join(self.p.basedir(package), *parts) == directory
                ):
                    found.update(n for n, _, _ in r.names if self.find(directory, [n]).depth)
            self._faces[package] = found
        return found

    def edges(self, file: str, request: Request) -> list[Edge]:
        """The files that one request reaches, without the packages that Python
        runs on the way to them."""
        return [e for e in self._reach(file, request) if e.target != file]

    def _reach(self, file: str, request: Request) -> list[Edge]:
        dots = "." * request.level
        edge = Edge(
            file,
            dots + request.module,
            request.line,
            request.column,
            typing=request.typing,
            kind=request.kind,
        )
        if request.kind == "all":
            found = self.find(dirname(file), [request.module])
            if not found.depth or not found.file or self.binds(file, file, request.module):
                return []
            return [self._to(edge, found.file)]
        parts = request.module.split(".") if request.module else []
        if request.level:
            directory = self.base(file, request.level)
            found = self.find(directory, parts) if directory is not None else None
        else:
            if not parts:
                return []
            found = self.absolute(file, request.module)
            if not found:
                return [self._unknown(edge, request)]
        missing = [] if request.optional else [edge]
        if not found:
            return missing
        if found.depth < len(parts):
            return self._partial(edge, request, found, parts) or missing
        if request.kind != "from":
            return [self._to(edge, found.file)] if found.file else []
        out: dict[str, Edge] = {}
        for name, line, column in request.names:
            at = replace(edge, line=line, column=column)
            spec = edge.spec + ("" if edge.spec.endswith(".") or not edge.spec else ".") + name
            package = found.file is None or basename(found.file) == "__init__.py"
            if package and name != "*" and not self.binds(file, found.file, name):
                inner = self.find(found.directory, [name])
                if inner.depth:
                    if inner.file:
                        out.setdefault(inner.file, self._to(replace(at, spec=spec), inner.file))
                    continue
                if self._outside(found.directory, [name]):
                    continue
            if found.file:
                out.setdefault(found.file, self._to(edge, found.file))
            elif request.level and not request.optional:
                out.setdefault(spec, replace(at, spec=spec))
        return list(out.values())

    def _to(self, edge: Edge, target: str) -> Edge:
        return replace(edge, target=target, workspace=self.p.owner(target))

    def _unknown(self, edge: Edge, request: Request) -> Edge:
        if not request.optional and self.elsewhere(edge.source, request.module):
            return edge
        return replace(edge, external=True)

    def _partial(self, edge: Edge, request: Request, found: Found, parts: list[str]) -> list[Edge]:
        external = [replace(edge, external=True)]
        if not request.level and not found.file:
            return [self._unknown(edge, request)]
        rest = parts[found.depth :]
        if found.file and basename(found.file) == "__init__.py":
            parsed = self.sources.get(found.file)
            if parsed and parsed.extends_path:
                return external
            # `import_module("package.object")` fails, but a package can put an
            # object with a module name in `sys.modules`, as `six.moves` does.
            if self.binds(edge.source, found.file, rest[0]):
                return [self._to(edge, found.file)]
        if any(self._outside(found.directory, rest[:n]) for n in range(1, len(rest) + 1)):
            return external
        return []

    def named(self, file: str, text: str) -> str | None:
        """The module that a string such as `package.module.function` names."""
        name = text.partition(":")[0]
        found = self.absolute(file, name)
        parts = name.split(".")
        if not found or not found.file:
            return None
        if basename(found.file) == "__init__.py" and found.depth < 2 and len(parts) > 1:
            # A string such as `app.name` can be a key, so the package alone
            # does not prove that the string names a module.
            return found.file if self.binds(file, found.file, parts[1]) else None
        return found.file


def _generated(w: Workspace) -> list[str]:
    return [join(w.dir, f) for f in w.manifest.generated]


def bind_entries(project: Project, resolver: Resolver):
    """Marks the modules that the manifests name as entry points."""
    for w in project.workspaces.values():
        for text in w.manifest.objects:
            name = text.partition(":")[0].strip()
            found = resolver._search(project.source_roots(w), name.split("."))
            if found and found.file:
                project.entries.add(found.file)
