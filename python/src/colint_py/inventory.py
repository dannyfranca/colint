import os
import stat
import subprocess

from .globs import matches

SKIP = {
    ".colint-py",
    ".eggs",
    ".git",
    ".hg",
    ".mypy_cache",
    ".nox",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "node_modules",
    "site-packages",
    "venv",
}


def is_source(path: str) -> bool:
    return path.endswith(".py")


def _listed(root: str) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout
    return os.fsdecode(out).split("\0")


def _walked(root: str) -> list[str]:
    paths = []
    for directory, folders, names in os.walk(root):
        folders[:] = [f for f in folders if f not in SKIP]
        base = os.path.relpath(directory, root)
        paths += [n if base == "." else base.replace(os.sep, "/") + "/" + n for n in names]
    return paths


def _usable(root: str, path: str) -> bool:
    full = os.path.join(root, path)
    try:
        # A linked source is a second name for one module, so only its own
        # path is a node in the graph. A linked manifest is still a manifest.
        if is_source(path) and os.path.islink(full):
            return False
        return stat.S_ISREG(os.stat(full).st_mode)
    except OSError:
        return False


def inventory(root: str, ignore: list[str]) -> list[str]:
    versioned = os.path.exists(os.path.join(root, ".git"))
    paths = _listed(root) if versioned else _walked(root)
    return sorted(
        {
            p
            for p in paths
            if p
            and not SKIP.intersection(p.split("/"))
            and not matches(p, ignore)
            and _usable(root, p)
        }
    )
