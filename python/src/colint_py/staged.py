import os
import re
import shutil
import tempfile
from collections.abc import Callable
from typing import TypeVar

from .git import git, names
from .paths import inside, locate

T = TypeVar("T")
PREFIX = "colint-py-index-"


class StagedError(Exception):
    pass


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _sweep():
    """Removes the snapshots of the checks that were killed."""
    top = tempfile.gettempdir()
    for name in os.listdir(top):
        pid = re.match(re.escape(PREFIX) + r"(\d+)-", name)
        if pid and int(pid[1]) != os.getpid() and not _alive(int(pid[1])):
            shutil.rmtree(os.path.join(top, name), ignore_errors=True)


def _link(root: str, snapshot: str, path: str, target: str):
    """Writes a link that reaches the staged copy of a file in the repository,
    or the same file as before for a target outside of it."""
    source = os.path.join(snapshot, path)
    named = os.path.abspath(os.path.join(root, os.path.dirname(path), target))
    original = locate(root, named)
    if inside(original, root):
        moved = os.path.isabs(target) or original != named
        target = os.path.join(snapshot, os.path.relpath(original, root)) if moved else target
    elif not os.path.isabs(target):
        target = original
    os.makedirs(os.path.dirname(source), exist_ok=True)
    os.symlink(target, source)


def _write(root: str, snapshot: str):
    # The written tree is what a commit records, so it omits the entries that
    # only have the intent to add.
    tree = os.fsdecode(git(root, "write-tree")).strip()
    files, links = [], []
    for row in names(git(root, "ls-tree", "-r", "-z", tree)):
        info, _, path = row.partition("\t")
        mode, _, sha = info.split(" ")
        if mode == "120000":
            links.append((path, sha))
        elif mode.startswith("100"):
            files.append(path)
    if files:
        git(
            root,
            "checkout-index",
            "--ignore-skip-worktree-bits",
            f"--prefix={snapshot}/",
            "--stdin",
            "-z",
            data=b"".join(os.fsencode(f) + b"\0" for f in files),
        )
    for path, sha in links:
        _link(root, snapshot, path, os.fsdecode(git(root, "cat-file", "blob", sha)))


def staged(root: str, config: str | None, check: Callable[[str, str | None], T]) -> T:
    """Runs a check on a temporary copy of the Git index."""
    if git(root, "rev-parse", "--show-prefix").strip():
        raise StagedError("Use the repository root for --staged.")
    if git(root, "ls-files", "--unmerged", "-z"):
        raise StagedError("Resolve merge conflicts before checking staged changes.")
    _sweep()
    snapshot = os.path.realpath(tempfile.mkdtemp(prefix=f"{PREFIX}{os.getpid()}-"))
    try:
        _write(root, snapshot)
        if config:
            path = locate(root, config)
            if inside(path, root):
                config = os.path.join(snapshot, os.path.relpath(path, root))
        return check(snapshot, config)
    finally:
        shutil.rmtree(snapshot, ignore_errors=True)
