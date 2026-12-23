import ast
import io
import os
import re
import tokenize
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import takewhile

from .names import Moved, module_path
from .parser import DOTTED, Columns, called, syntax_tree, text_argument
from .paths import basename, dirname, join

BOM = b"\xef\xbb\xbf"
FROM = re.compile(r"from(.*?)\bimport\b", re.DOTALL)
LITERAL = re.compile(r"[rRuU]?('''|\"\"\"|'|\")")


@dataclass
class Edit:
    """One change in the text of a file. The offsets count bytes."""

    file: str
    path: str
    line: int
    column: int
    spec: str
    next: str
    start: int
    end: int
    text: str
    # The number of lines that the change adds.
    grows: int
    # The line in `path` after the changes. `line` is the line before them.
    path_line: int = 0

    def dump(self) -> dict:
        hidden = ("start", "end", "text", "grows")
        return {k: v for k, v in vars(self).items() if k not in hidden}


@dataclass
class Review:
    """A place that a person must check. The moves in `holds` cannot continue."""

    file: str
    path: str
    line: int
    column: int
    spec: str
    reason: str
    holds: list[str] = field(default_factory=list)
    path_line: int = 0

    def dump(self) -> dict:
        return dict(vars(self))


def _chain(node: ast.expr) -> tuple[ast.Name, list[str]] | None:
    """The first name and all the parts of an expression such as `a.b.c`."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return node, [node.id, *reversed(parts)]


def _comments(text: str) -> bool:
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError):
        return "#" in text
    return any(t.type == tokenize.COMMENT for t in tokens)


def _shown(alias: ast.alias) -> str:
    return f"{alias.name} as {alias.asname}" if alias.asname else alias.name


class Rewriter:
    """Finds the changes that one file needs after the moves."""

    def __init__(self, moved: Moved, file: str, source: bytes):
        self.m = moved
        self.r = moved.before
        self.p = moved.before.p
        self.file = file
        self.path = moved.at(file)
        self.edits: list[Edit] = []
        self.reviews: list[Review] = []
        self.shift = len(BOM) if source.startswith(BOM) else 0
        self.source = source[self.shift :]
        self.column = Columns(self.source)
        self.starts = [0]
        for line in self.source.splitlines(keepends=True):
            self.starts.append(self.starts[-1] + len(line))
        # The new name of each `import a.b.c` that has no `as` name.
        self.renamed: dict[str, str] = {}

    def run(self) -> "Rewriter":
        tree = syntax_tree(self.source)
        # Every parent comes before its children, so the first chain at a
        # position is the longest one.
        nodes = list(ast.walk(tree))
        for node in nodes:
            if isinstance(node, ast.ImportFrom):
                self._from(node)
            elif isinstance(node, ast.Import):
                for a in node.names:
                    self._import(node, a)
            elif isinstance(node, ast.Call):
                self._call(node)
        self._attributes(nodes)
        self._exports()
        if self.edits and not self._encoded():
            self.reject("The encoding of the file is not UTF-8")
        return self

    def reject(self, reason: str):
        self.edits = []
        self._review(1, 1, self.file, reason, self._involved([]))

    def _encoded(self) -> bool:
        try:
            encoding, _ = tokenize.detect_encoding(io.BytesIO(self.source).readline)
            self.source.decode("utf-8")
        except (SyntaxError, UnicodeDecodeError):
            return False
        return encoding in ("utf-8", "ascii")

    def _span(self, node) -> tuple[int, int]:
        return (
            self.starts[node.lineno - 1] + node.col_offset,
            self.starts[node.end_lineno - 1] + node.end_col_offset,
        )

    def _slice(self, start: int, end: int) -> str:
        return self.source[start:end].decode("utf-8", "replace")

    def _edit(self, node, spec: str, next: str, start: int, end: int, text: str):
        self.edits.append(
            Edit(
                self.file,
                self.path,
                node.lineno,
                self.column(node),
                spec,
                next,
                start + self.shift,
                end + self.shift,
                text,
                text.count("\n") - self.source.count(b"\n", start, end),
            )
        )

    def _review(self, line: int, column: int, spec: str, reason: str, holds: list[str]):
        self.reviews.append(Review(self.file, self.path, line, column, spec, reason, holds))

    def _involved(self, modules: list[str]) -> list[str]:
        """The moves that a failed change keeps back: the moves of the modules
        that the code names, or else the move of the file itself."""
        moves = self.m.moves
        named = [m + ".py" for m in modules if m + ".py" in moves]
        if named:
            return named
        if self.file in moves:
            return [self.file]
        return [
            f
            for f in {t for r in self.r.sources[self.file].requests for t in self._targets(r)}
            if f in moves
        ]

    def _targets(self, request) -> list[str]:
        return [e.target for e in self.r.edges(self.file, request) if e.target]

    def _hold(self, node, spec: str, reason: str, modules: list[str]):
        self._review(node.lineno, self.column(node), spec, reason, self._involved(modules))

    def _empty(self, node, spec: str, folder: str) -> bool:
        """Whether an import names a folder that the moves remove."""
        holds = self.m.leaving(folder) if folder in self.p.folders else []
        if holds:
            reason = f"The folder {folder} has no module after the moves"
            self._review(node.lineno, self.column(node), spec, reason, holds)
        return bool(holds)

    # `import a.b.c`

    def _import(self, statement: ast.Import, node: ast.alias):
        parts = node.name.split(".")
        found = self.r.absolute(self.file, node.name)
        if not found:
            return
        module = module_path(found)
        if found.depth < len(parts):
            if module + ".py" in self.m.moves:
                self._hold(node, node.name, "Only a part of the name is a module", [module])
            return
        if self._empty(node, node.name, module):
            return
        next = self.m.absolute(self.path, self.m.place(module), [], self._root(module, parts))
        if next is None:
            self._hold(node, node.name, "No import name reaches the new place", [module])
            return
        if next == node.name:
            return
        start, _ = self._span(node)
        end = start + len(node.name.encode())
        if self._slice(start, end) != node.name:
            self._hold(node, node.name, "The name is not in one piece", [module])
            return
        if not node.asname and len(parts) == 1:
            # The code keeps the short name that it uses now.
            if len(statement.names) == 1:
                start, end = self._span(statement)
                next = f"from {next.rpartition('.')[0]} import {node.name}"
                self._edit(node, f"import {node.name}", next, start, end, next)
            else:
                next = f"{next} as {node.name}"
                self._edit(node, node.name, next, start, end, next)
            return
        self._edit(node, node.name, next, start, end, next)
        if not node.asname:
            self.renamed[node.name] = next

    def _root(self, module: str, parts: list[str]) -> str:
        for _ in parts:
            module = dirname(module)
        return module

    # `from a.b import c`

    def _from(self, node: ast.ImportFrom):
        parts = node.module.split(".") if node.module else []
        spec = "." * node.level + (node.module or "")
        if node.level:
            base = self.r.base(self.file, node.level)
            if base is None:
                return
            module = join(base, *parts)
        else:
            found = self.r.absolute(self.file, node.module)
            if not found:
                return
            module = module_path(found)
            if found.depth < len(parts):
                if module + ".py" in self.m.moves:
                    self._hold(node, spec, "Only a part of the name is a module", [module])
                return
        groups: dict[str, list[ast.alias]] = defaultdict(list)
        inner: dict[str, list[str]] = defaultdict(list)
        for a in node.names:
            home, submodule = self._home(module, a.name)
            if submodule and self._empty(a, f"{spec}.{a.name}", join(module, a.name)):
                return
            groups[home].append(a)
            if submodule:
                inner[home].append(a.name)
        texts = {}
        for home, aliases in groups.items():
            if node.level and home == module and self.path == self.file:
                texts[home] = spec
                continue
            text = self.m.relative(self.path, home) if node.level else None
            if text is None:
                text = self.m.absolute(self.path, home, inner[home], self._root(module, parts))
            if text is None and not node.level and home == module:
                # An import of a file that the project does not list, such as
                # the output of a build, stays as it is.
                text = spec
            if text is None:
                names = [module, *(join(module, a.name) for a in aliases)]
                self._hold(node, spec, "No import name reaches the new place", names)
                return
            texts[home] = text
        if set(texts.values()) != {spec}:
            self._replace(node, spec, module, groups, texts)

    def _home(self, module: str, name: str) -> tuple[str, bool]:
        """The module path that gives a name after the moves, and whether the
        name is a submodule of it."""
        package = join(module, "__init__.py") if module in self.p.packages else None
        folder = package or module + ".py" not in self.p.sources
        if folder and name != "*" and not self.r.binds(self.file, package, name):
            found = self.r.find(module, [name])
            if found.depth:
                return dirname(self.m.at(found.file)) if found.file in self.m.moves else module, (
                    True
                )
        return self.m.place(module), False

    def _replace(self, node: ast.ImportFrom, spec: str, module: str, groups: dict, texts: dict):
        start, end = self._span(node)
        statement = self._slice(start, end)
        head = FROM.match(statement)
        largest = max(groups, key=lambda h: (texts[h] == spec, bool(texts[h]), len(groups[h])))
        text = texts[largest]
        if len(groups) == 1 and text:
            size = len(head[1].encode())
            at = start + len("from")
            self._edit(node, spec, text, at, at + size, f" {text} ")
            return
        added = [self._statement(texts[h], groups[h]) for h in groups if h != largest]
        kept = None
        if text:
            kept = self._without(node, [a for h in groups if h != largest for a in groups[h]])
            if kept is not None:
                kept = f"from {text} import{kept}"
        elif not _comments(statement):
            kept = self._statement(text, groups[largest])
        if kept is None:
            names = [join(module, a.name) for a in node.names]
            self._hold(node, spec, "The import has comments between its names", names)
            return
        line = self.starts[node.lineno - 1]
        indent = self._slice(line, start)
        full = self.source[line : self.starts[node.lineno]]
        newline = "\r\n" if full.endswith(b"\r\n") else "\n"
        separator = "; " if indent.strip() else newline + indent
        shown = "; ".join([*added, self._statement(text, groups[largest])])
        before = f"from {spec} import {', '.join(map(_shown, node.names))}"
        self._edit(node, before, shown, start, end, separator.join([*added, kept]))

    def _statement(self, module: str, names: list[ast.alias]) -> str:
        listed = ", ".join(map(_shown, names))
        return f"from {module} import {listed}" if module else f"import {listed}"

    def _without(self, node: ast.ImportFrom, removed: list[ast.alias]) -> str | None:
        """The text after `import` without some names, or None if a comment
        between the names could lose its place."""
        start, end = self._span(node)
        begin = start + len(FROM.match(self._slice(start, end))[0].encode())
        spans = [self._span(a) for a in node.names]
        keep = [a not in removed for a in node.names]
        out, at = "", begin
        last = max(i for i, k in enumerate(keep) if k)
        for i, k in enumerate(keep):
            if k or i > last:
                continue
            cut = self._slice(spans[i][0], spans[i + 1][0])
            if _comments(cut):
                return None
            out += self._slice(at, spans[i][0])
            at = spans[i + 1][0]
        out += self._slice(at, spans[last][1])
        if last < len(keep) - 1:
            if _comments(self._slice(spans[last][1], spans[-1][1])):
                return None
            out += self._slice(spans[-1][1], end)
        else:
            out += self._slice(spans[last][1], end)
        return out

    # `import_module("a.b.c")` and `patch("a.b.c.name")`

    def _call(self, node: ast.Call):
        kind, text = called(node), text_argument(node)
        if not kind or not text or (kind == "patch" and not DOTTED.fullmatch(text.value)):
            return
        value = text.value
        if value.startswith("."):
            request = next(
                r
                for r in self.r.sources[self.file].requests
                if (r.kind, r.line, r.column) == (kind, text.lineno, self.column(text))
            )
            targets = [t.removesuffix(".py") for t in self._targets(request)]
            if self.file in self.m.moves or any(t + ".py" in self.m.moves for t in targets):
                self._hold(text, value, "The name is relative to a package argument", targets)
            return
        name = value.partition(":")[0]
        if kind == "patch" and not self.r.named(self.file, value):
            return
        found = self.r.absolute(self.file, name)
        if not found or not found.file:
            return
        module = module_path(found)
        parts = name.split(".")[: found.depth]
        after = self.m.absolute(self.path, self.m.place(module), [], self._root(module, parts))
        old = ".".join(parts)
        if after == old:
            return
        start, end = self._span(text)
        literal = self._slice(start, end)
        quote = LITERAL.match(literal)
        if after is None:
            self._hold(text, value, "No import name reaches the new place", [module])
        elif not quote or literal != f"{quote[0]}{value}{quote[1]}":
            self._hold(text, value, "The string is not in one piece", [module])
        else:
            at = start + len(quote[0])
            next_value = after + value[len(old) :]
            self._edit(text, value, next_value, at, at + len(old.encode()), after)

    # `a.b.c.name` after `import a.b.c`

    def _attributes(self, nodes: list[ast.AST]):
        inner = {id(n.value) for n in nodes if isinstance(n, ast.Attribute)}
        chains = [
            (n, *chain)
            for n in nodes
            if isinstance(n, (ast.Attribute, ast.Name)) and id(n) not in inner
            for chain in [_chain(n)]
            if chain
        ]
        self._shadowed(nodes, chains)
        rest = []
        for node, _, parts in chains:
            old = next(
                (
                    ".".join(parts[:n])
                    for n in range(len(parts), 1, -1)
                    if ".".join(parts[:n]) in self.renamed
                ),
                None,
            )
            if not old:
                rest.append((node, parts))
                continue
            for _ in range(len(parts) - old.count(".") - 1):
                node = node.value
            start, end = self._span(node)
            if self._slice(start, end) == old:
                self._edit(node, old, self.renamed[old], start, end, self.renamed[old])
            else:
                self._hold(node, old, "The name is not in one piece", self._modules(old))
        self._lost(rest)
        self._borrowed(nodes, rest)

    def _modules(self, name: str) -> list[str]:
        return [module_path(self.r.absolute(self.file, name))]

    def _shadowed(self, nodes: list[ast.AST], chains: list):
        """Keeps back a changed `import a.b` if the first name of the old or
        the new module has a different meaning in the file."""
        if not self.renamed:
            return
        bound: set[str] = set()
        packages: set[str] = set()
        for n in nodes:
            if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
                bound.add(n.id)
            elif isinstance(n, ast.arg):
                bound.add(n.arg)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) or (
                isinstance(n, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and n.name
            ):
                bound.add(n.name)
            elif isinstance(n, ast.MatchMapping) and n.rest:
                bound.add(n.rest)
            elif isinstance(n, ast.ImportFrom):
                bound.update(a.asname or a.name for a in n.names)
            elif isinstance(n, ast.Import):
                bound.update(a.asname for a in n.names if a.asname)
                packages.update(a.name.split(".")[0] for a in n.names if not a.asname)
        read = {root.id for _, root, _ in chains}
        for old, new in self.renamed.items():
            first, other = old.split(".")[0], new.split(".")[0]
            clash = first if first in bound else other if other in bound else None
            if other in read and other not in packages:
                clash = other
            if clash:
                reason = f"The name {clash} has a different meaning in the file"
                self._review(1, 1, old, reason, self._involved(self._modules(old)))

    def _lost(self, chains: list):
        """Keeps back a changed `import a.b.c` if other code in the file needs
        it to load `a.b`."""
        names = [
            r.module
            for r in self.r.sources[self.file].requests
            if r.kind == "import" and r.module not in self.renamed
        ]
        after = [x.split(".") for x in (*names, *self.renamed.values())]
        for node, parts in chains:
            for old in self.renamed:
                pairs = zip(parts, old.split("."), strict=False)
                shared = [a for a, _ in takewhile(lambda x: x[0] == x[1], pairs)]
                if shared and not any(x[: len(shared)] == shared for x in after):
                    reason = f"No other import loads {'.'.join(shared)}"
                    self._hold(node, ".".join(parts), reason, self._modules(old))
                    break

    def _borrowed(self, nodes: list[ast.AST], chains: list):
        """Keeps back the move of a module that the file reaches only as an
        attribute of its package. A different file imports the module."""
        known: dict[str, str] = {}
        for n in nodes:
            if isinstance(n, ast.Import):
                for a in n.names:
                    found = self.r.absolute(self.file, a.name)
                    parts = a.name.split(".")
                    if found and found.depth == len(parts):
                        module = module_path(found)
                        top = join(self._root(module, parts), parts[0])
                        known[a.asname or parts[0]] = module if a.asname else top
            elif isinstance(n, ast.ImportFrom):
                base = self._base(n)
                if base is not None:
                    for a in n.names:
                        known.setdefault(a.asname or a.name, join(base, a.name))
        for node, parts in chains:
            at = known.get(parts[0])
            if at is None:
                continue
            for part in parts[1:]:
                package = self.r.sources.get(join(at, "__init__.py"))
                if at not in self.p.folders or (package and part in package.bound):
                    break
                at = join(at, part)
                if at not in self.p.packages and at + ".py" in self.m.moves:
                    reason = "The code reaches the module as an attribute of its package"
                    self._hold(node, ".".join(parts), reason, [at])
                    break

    def _base(self, node: ast.ImportFrom) -> str | None:
        if node.level:
            base = self.r.base(self.file, node.level)
            return None if base is None else join(base, *(node.module or "").split("."))
        found = self.r.absolute(self.file, node.module)
        complete = found and found.depth == node.module.count(".") + 1
        return module_path(found) if complete else None

    # `__all__ = ["c"]`

    def _exports(self):
        parsed = self.r.sources[self.file]
        for r in parsed.requests:
            if r.kind != "all" or r.module in parsed.bound:
                continue
            for target in self._targets(r):
                if target in self.m.moves:
                    reason = "The package exports the module by its name"
                    self._review(r.line, r.column, r.module, reason, [target])


def apply_edits(source: bytes, edits: list[Edit]) -> bytes:
    for e in sorted(edits, key=lambda e: e.start, reverse=True):
        source = source[: e.start] + e.text.encode() + source[e.end :]
    return source


def rewrite(moved: Moved) -> tuple[dict[str, bytes], list[Edit], list[Review]]:
    """The new text of each changed file, the changes and the open reviews."""
    p, graphs = moved.session.project, moved.session.graphs
    if not moved.moves:
        return {}, [], []
    users = {x.source for x in (*graphs.edges, *graphs.uses) if x.target in moved.moves}
    users.update(moved.moves)
    # A different file needs a change only if it names a removed folder, or if
    # it reaches a moved module as an attribute of a package.
    stems = {r"\.\s*" + re.escape(basename(f).removesuffix(".py")) for f in moved.moves}
    stems |= {r"\b" + re.escape(basename(d)) for d in p.folders - moved.after.p.folders}
    named = re.compile(rf"(?:{'|'.join(sorted(stems))})\b".encode())
    texts, edits, reviews = {}, [], []
    for file in p.files:
        parsed = moved.before.sources[file]
        if parsed.issue:
            continue
        path = os.path.join(p.root, file)
        with open(path, "rb") as f:
            source = f.read()
        if file not in users and not named.search(source):
            continue
        done = Rewriter(moved, file, source).run()
        if os.path.islink(path) and (done.edits or file in moved.moves):
            done.reject("The file is a link")
        edits += sorted(done.edits, key=lambda e: e.start)
        reviews += done.reviews
        if done.edits:
            texts[file] = apply_edits(source, done.edits)
    return texts, edits, reviews


def settle(edits: list[Edit], reviews: list[Review]):
    """Gives each place its line after the changes."""
    growing: dict[str, list[Edit]] = defaultdict(list)
    for e in edits:
        if e.grows:
            growing[e.file].append(e)
    for x in (*edits, *reviews):
        before = (e.grows for e in growing[x.file] if (e.line, e.column) < (x.line, x.column))
        x.path_line = x.line + sum(before)
