from functools import reduce

from .paths import ancestor, basename, dirname, inside


def home(file: str) -> str:
    """The directory where a module lives.

    Python imports `pay/__init__.py` and `pay.py` as the same module `pay`, so
    both live in the parent of `pay`. A module that becomes a package thus
    keeps its scope.
    """
    directory = dirname(file)
    return dirname(directory) if basename(file) == "__init__.py" else directory


def visible(source: str, target: str) -> bool:
    d, t = home(source), home(target)
    return inside(t, d) or inside(d, t)


def lowest(consumers: list[str]) -> str:
    """The lowest directory that contains all the consumers."""
    return reduce(ancestor, map(dirname, consumers))


def misplaced(file: str, consumers: list[str], sees) -> bool:
    if not consumers:
        return False
    if not all(sees(c, file) for c in consumers):
        return True
    scope, current = reduce(ancestor, map(home, consumers)), dirname(file)
    return scope != current and inside(scope, current)
