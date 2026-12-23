import os
import re
from collections import Counter

from .names import Moved
from .paths import basename, inside, relative
from .rewrite import Edit, Review

# A larger file is data. A person does not write the module names in it.
LARGE = 1_000_000
LOCKS = (".lock", "-lock.json", "-lock.yaml")


def _old_names(moved: Moved) -> dict[str, str]:
    """The texts that name the old place of each module."""
    p = moved.session.project
    out: dict[str, str] = {}
    for file in moved.moves:
        out[file] = file
        w = p.owner(file)
        for root in dict.fromkeys([w.dir, *p.source_roots(w), *moved.before.roots(file)]):
            local = relative(file, root) if inside(file, root) else file
            # A name such as `card` or `card.py` is too common to prove a relation.
            if "/" in local:
                out[local] = file
                out[local.removesuffix(".py").replace("/", ".")] = file
    return out


def _alone(moved: Moved) -> list[str]:
    """The moved files that their base name identifies in their project."""
    p = moved.session.project
    count = Counter((p.owner(f).dir, basename(f)) for f in p.files)
    return [f for f in moved.moves if count[p.owner(f).dir, basename(f)] == 1]


def _any(texts: list[bytes]) -> bytes:
    return b"|".join(re.escape(t) for t in sorted(texts, key=len, reverse=True))


def mentions(moved: Moved, edits: list[Edit]) -> list[Review]:
    """The texts, such as a document or a CI file, that still name an old place."""
    if not moved.moves:
        return []
    p, names = moved.session.project, _old_names(moved)
    needles: dict[bytes, list[bytes]] = {}
    for n in names:
        stem = basename(names[n]).removesuffix(".py")
        needles.setdefault(stem.encode(), []).append(n.encode())
    identified = _alone(moved)
    modules = set(p.files)
    changed: dict[str, list[Edit]] = {}
    for e in edits:
        changed.setdefault(e.file, []).append(e)
    out = []
    for file in sorted(p.paths):
        path = os.path.join(p.root, file)
        if basename(file).endswith(LOCKS) or os.path.islink(path) or not os.path.isfile(path):
            continue
        if os.path.getsize(path) > LARGE:
            continue
        with open(path, "rb") as f:
            source = f.read()
        # The plain search is much faster than the pattern for most files.
        present = [n for stem in needles if stem in source for n in needles[stem] if n in source]
        # Code can join the folder and the file name, as in `SOURCE / "card.py"`.
        quoted = {
            basename(f): f
            for f in identified
            if file in modules and p.owner(file) is p.owner(f) and basename(f).encode() in source
        }
        if not (present or quoted) or b"\0" in source:
            continue
        found: list[re.Match[bytes]] = []
        if present:
            found += re.finditer(rb"(?<![\w./])(?:" + _any(present) + rb")(?![\w/])", source)
        if quoted:
            alone = _any([n.encode() for n in quoted])
            found += re.finditer(rb"(?<=[\"'])(?:" + alone + rb")(?=[\"'])", source)
        for m in sorted(found, key=lambda m: m.start()):
            if any(e.start < m.end() and m.start() < e.end for e in changed.get(file, ())):
                continue
            text = m[0].decode()
            begin = source.rfind(b"\n", 0, m.start()) + 1
            out.append(
                Review(
                    file,
                    moved.at(file),
                    source.count(b"\n", 0, begin) + 1,
                    len(source[begin : m.start()].decode("utf-8", "replace")) + 1,
                    text,
                    f"The text names the old place of {moved.at(names.get(text) or quoted[text])}",
                )
            )
    # A stale name in the code can stop the program. One in a document cannot.
    return sorted(out, key=lambda r: r.file not in modules)
