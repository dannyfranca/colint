from dataclasses import dataclass
from keyword import iskeyword

from .paths import ancestor, basename, dirname, inside, join, relative
from .resolver import Found, Resolver
from .session import Session


@dataclass
class Moved:
    """A project before and after its moves.

    A module path here is a file path without `.py`, or the folder of a package.
    """

    session: Session
    moves: dict[str, str]

    def __post_init__(self):
        self.before = self.session.resolver
        sources = {self.at(f): p for f, p in self.before.sources.items()}
        self.after = Resolver(self.session.project.moved(self.moves), sources)

    def at(self, file: str) -> str:
        return self.moves.get(file, file)

    def place(self, module: str) -> str:
        """The module path after the moves."""
        return self.at(module + ".py").removesuffix(".py")

    def leaving(self, directory: str) -> list[str]:
        """The moves that take the last module out of a folder."""
        if directory in self.after.p.folders:
            return []
        return [f for f in self.moves if inside(f, directory)]

    def absolute(self, file: str, module: str, inner: list[str], root: str) -> str | None:
        """The absolute name that reaches a module path from a file.

        `inner` lists the submodules that the name must also reach. The result
        is empty if the module path is a source root. The root that the code
        used before the moves comes first.
        """
        after = self.after
        roots = [root, *after.roots(file), *after.foreign(after.p.owner(file))]
        for r in dict.fromkeys(roots):
            if not inside(module, r):
                continue
            parts = relative(module, r).split("/") if module != r else []
            if not all(p.isidentifier() and not iskeyword(p) for p in parts):
                continue
            wanted = {".".join([*parts, n]): join(module, n) for n in inner}
            if parts and not wanted:
                wanted = {".".join(parts): module}
            if wanted and all(self._reaches(file, n, m) for n, m in wanted.items()):
                return ".".join(parts)
        return None

    def _reaches(self, file: str, name: str, module: str) -> bool:
        found = self.after.absolute(file, name)
        return bool(found) and found.depth == name.count(".") + 1 and module_path(found) == module

    def relative(self, file: str, module: str) -> str | None:
        """The relative name, or None if it leaves the top-level package."""
        directory = dirname(file)
        base = ancestor(directory, module)
        roots = [r for r in self.after.roots(file) if inside(directory, r)]
        top = max(roots, key=lambda r: 0 if r == "." else r.count("/") + 1, default=".")
        if base == top or not inside(base, top):
            return None
        level = 1 if base == directory else relative(directory, base).count("/") + 2
        rest = "" if module == base else relative(module, base).replace("/", ".")
        return "." * level + rest


def module_path(found: Found) -> str:
    if found.file is None or basename(found.file) == "__init__.py":
        return found.directory
    return found.file.removesuffix(".py")
