import ast
import re
import sys
import warnings
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field

DOTTED = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)+(?::[^\W\d][\w.]*)?")
GUARDED = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}
IMPORTERS = {"import_module", "__import__", "importorskip"}
PATCHERS = {"patch", "setattr", "delattr"}
# Code that reads these names can find its data files by its own location.
LOCATION = {"__file__", "__package__", "__path__", "__spec__"}


@dataclass
class Request:
    """One import statement, or one call that names a module in a string."""

    kind: str  # "import", "from", "call", "patch" or "all"
    module: str
    line: int
    column: int
    level: int = 0
    names: list[tuple[str, int, int]] = field(default_factory=list)
    typing: bool = False
    optional: bool = False


@dataclass
class Issue:
    line: int
    column: int
    message: str


@dataclass
class Parsed:
    requests: list[Request] = field(default_factory=list)
    mentions: list[tuple[str, int, int]] = field(default_factory=list)
    bound: set[str] = field(default_factory=set)
    script: bool = False
    extends_path: bool = False
    # The line where the code first reads its own location, or zero.
    located: int = 0
    issue: Issue | None = None

    def dump(self) -> dict:
        return {**asdict(self), "bound": sorted(self.bound)}

    @classmethod
    def load(cls, data: dict) -> "Parsed":
        return cls(
            requests=[
                Request(**{**r, "names": [tuple(n) for n in r["names"]]}) for r in data["requests"]
            ],
            mentions=[tuple(m) for m in data["mentions"]],
            bound=set(data["bound"]),
            script=data["script"],
            extends_path=data["extends_path"],
            located=data["located"],
            issue=Issue(**data["issue"]) if data["issue"] else None,
        )


def syntax_tree(source: bytes) -> ast.Module:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(source)


def _name(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else None


def _condition(test: ast.expr) -> tuple[bool, bool]:
    """Whether the body and the else branch run only in a type checker."""
    if _name(test) == "TYPE_CHECKING":
        return True, False
    negated = isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
    return False, negated and _name(test.operand) == "TYPE_CHECKING"


def _guarded(handler: ast.ExceptHandler) -> bool:
    kind = handler.type
    kinds = kind.elts if isinstance(kind, ast.Tuple) else [kind]
    return kind is None or any(_name(k) in GUARDED for k in kinds)


def _main_guard(node: ast.stmt) -> bool:
    if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
        return False
    sides = [node.test.left, *node.test.comparators]
    return any(_name(s) == "__name__" for s in sides) and any(
        isinstance(s, ast.Constant) and s.value == "__main__" for s in sides
    )


def called(node: ast.Call) -> str | None:
    """The kind of request that a call makes with its first argument."""
    name = _name(node.func)
    if name in IMPORTERS:
        return "call"
    if name in PATCHERS:
        return "patch"
    if (
        name == "dict"
        and isinstance(node.func, ast.Attribute)
        and _name(node.func.value) == "patch"
    ):
        return "patch"
    return None


def text_argument(node: ast.Call) -> ast.Constant | None:
    args = node.args or [k.value for k in node.keywords if k.arg in ("name", "target")]
    first = args[0] if args else None
    return first if isinstance(first, ast.Constant) and isinstance(first.value, str) else None


def _targets(node: ast.expr) -> Iterator[str]:
    if isinstance(node, ast.Name):
        yield node.id
    elif isinstance(node, ast.Starred):
        yield from _targets(node.value)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for x in node.elts:
            yield from _targets(x)


def _scope(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """The statements that run in the module scope."""
    stack = list(reversed(body))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        inner = [
            x
            for name in ("body", "orelse", "finalbody")
            for x in getattr(node, name, [])
            if isinstance(x, ast.stmt)
        ]
        for part in (*getattr(node, "handlers", []), *getattr(node, "cases", [])):
            inner += part.body
        stack.extend(reversed(inner))


def _bound(node: ast.stmt) -> Iterator[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        yield node.name
    elif isinstance(node, ast.Import):
        for a in node.names:
            yield a.asname or a.name.split(".")[0]
    elif isinstance(node, ast.ImportFrom):
        for a in node.names:
            yield a.asname or a.name
    elif isinstance(node, ast.Assign):
        for t in node.targets:
            yield from _targets(t)
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor)):
        yield from _targets(node.target)
    elif isinstance(node, (ast.With, ast.AsyncWith)):
        for item in node.items:
            if item.optional_vars:
                yield from _targets(item.optional_vars)
    elif sys.version_info >= (3, 12) and isinstance(node, ast.TypeAlias):
        yield node.name.id


def _listed(node: ast.stmt) -> list[ast.Constant]:
    """The names in `__all__`."""
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        targets = [node.target]
    else:
        return []
    if not any(_name(t) == "__all__" for t in targets) or node.value is None:
        return []
    return [
        x
        for part in ast.walk(node.value)
        if isinstance(part, (ast.List, ast.Tuple))
        for x in part.elts
        if isinstance(x, ast.Constant) and isinstance(x.value, str)
    ]


class Columns:
    """Converts the UTF-8 byte offsets of `ast` to columns that count from one."""

    def __init__(self, source: bytes):
        self.lines = None if source.isascii() else source.splitlines()

    def __call__(self, node) -> int:
        if self.lines is None or node.lineno > len(self.lines):
            return node.col_offset + 1
        return len(self.lines[node.lineno - 1][: node.col_offset].decode("utf-8", "replace")) + 1


def parse(source: bytes, package: bool = False) -> Parsed:
    try:
        tree = syntax_tree(source)
    except SyntaxError as err:
        return Parsed(issue=Issue(err.lineno or 1, max(err.offset or 1, 1), err.msg))
    except (ValueError, RecursionError, MemoryError) as err:
        return Parsed(issue=Issue(1, 1, str(err)))
    out = Parsed()
    column = Columns(source)
    arguments: set[int] = set()
    stack: list[tuple[ast.AST, bool, bool]] = [(tree, False, False)]
    while stack:
        node, typing, optional = stack.pop()
        if isinstance(node, ast.Import):
            for a in node.names:
                out.requests.append(
                    Request("import", a.name, a.lineno, column(a), typing=typing, optional=optional)
                )
        elif isinstance(node, ast.ImportFrom):
            out.requests.append(
                Request(
                    "from",
                    node.module or "",
                    node.lineno,
                    column(node),
                    node.level,
                    [(a.name, a.lineno, column(a)) for a in node.names],
                    typing,
                    optional,
                )
            )
        elif isinstance(node, ast.If):
            body, orelse = _condition(node.test)
            stack.append((node.test, typing, optional))
            stack.extend((x, typing or body, optional) for x in node.body)
            stack.extend((x, typing or orelse, optional) for x in node.orelse)
        elif isinstance(node, (ast.Try, ast.TryStar)):
            guarded = optional or any(_guarded(h) for h in node.handlers)
            stack.extend((x, typing, guarded) for x in (*node.body, *node.handlers))
            stack.extend((x, typing, optional) for x in (*node.orelse, *node.finalbody))
        elif isinstance(node, ast.JoinedStr):
            stack.extend(
                (x, typing, optional) for x in node.values if isinstance(x, ast.FormattedValue)
            )
        elif isinstance(node, ast.Constant):
            if (
                isinstance(node.value, str)
                and id(node) not in arguments
                and DOTTED.fullmatch(node.value)
            ):
                out.mentions.append((node.value, node.lineno, column(node)))
        elif isinstance(node, ast.Name):
            if node.id in LOCATION:
                out.located = min(out.located or node.lineno, node.lineno)
        else:
            if isinstance(node, ast.Call) and (kind := called(node)):
                text = text_argument(node)
                name = text.value if text else ""
                module = name.lstrip(".")
                level = len(name) - len(module)
                # `setattr(obj, "name", x)` names an attribute, not a module.
                if text and (kind == "call" or DOTTED.fullmatch(name)):
                    arguments.add(id(text))
                    out.requests.append(
                        Request(
                            kind, module, text.lineno, column(text), level, [], typing, optional
                        )
                    )
            stack.extend((x, typing, optional) for x in ast.iter_child_nodes(node))
    for node in _scope(tree.body):
        out.script = out.script or _main_guard(node)
        if package:
            out.bound.update(_bound(node))
            for x in _listed(node):
                out.requests.append(Request("all", x.value, x.lineno, column(x)))
    out.extends_path = package and "__path__" in out.bound
    out.requests.sort(key=lambda r: (r.line, r.column))
    out.mentions.sort(key=lambda m: m[1:])
    return out
