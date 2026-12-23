"""Root-relative POSIX paths. The root directory is "."."""

import os
import posixpath

basename = posixpath.basename


def dirname(path: str) -> str:
    return posixpath.dirname(path) or "."


def join(*parts: str) -> str:
    return posixpath.normpath(posixpath.join(*parts))


def inside(path: str, directory: str) -> bool:
    return directory == "." or path == directory or path.startswith(directory + "/")


def ancestor(a: str, b: str) -> str:
    while not inside(b, a):
        a = dirname(a)
    return a


def parents(directory: str):
    """The directory and each directory above it, up to and including the root."""
    while directory != ".":
        yield directory
        directory = dirname(directory)
    yield "."


def relative(path: str, directory: str) -> str:
    """The path below a directory that contains it."""
    if directory == ".":
        return path
    return "." if path == directory else path[len(directory) + 1 :]


def locate(root: str, path: str) -> str:
    """The absolute path, with a prefix that agrees with the real root.

    A link inside the root keeps its own name, because the inventory lists the
    link and not its target.
    """
    full = os.path.abspath(path)
    if inside(full, root):
        return full
    if os.path.realpath(full) == root:
        return root
    return os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))
