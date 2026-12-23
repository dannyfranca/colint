from collections import defaultdict

from .paths import basename, dirname, inside, join, relative
from .project import Project
from .session import Session


def subjects(session: Session) -> dict[str, str]:
    """The module that each test file is about.

    A pair contains only a test that is beside its module or in a test folder
    beside its module. The `tests` folder of a project is a separate tree, so
    its files stay in place when a module moves.
    """
    p, g = session.project, session.graphs
    targets: dict[str, set[str]] = defaultdict(set)
    imported: set[str] = set()
    for source, target in [
        *((e.source, e.target) for e in g.edges),
        *((u.source, u.target) for u in g.uses if u.kind == "patch"),
    ]:
        if target:
            targets[source].add(target)
            imported.add(target)
    named = {f.removesuffix(".py"): f for f in p.files if not p.dev(f) and not p.fixed(f)}
    out: dict[str, str] = {}
    for test in p.files:
        if not p.test(test) or p.fixed(test) or test in imported or _separate(p, test):
            continue
        stem = basename(test).removesuffix(".py").removeprefix("test_").removesuffix("_test")
        directory = dirname(test)
        subject = named.get(join(directory, stem))
        while not subject and directory != "." and p.test(join(directory, "x.py")):
            directory = dirname(directory)
            subject = named.get(join(directory, stem))
        if not subject:
            own = [t for t in targets[test] if not p.dev(t) and p.owner(t) is p.owner(test)]
            subject = own[0] if len(own) == 1 and not p.fixed(own[0]) else None
        if subject and inside(dirname(test), dirname(subject)):
            out[test] = subject
    return out


def _separate(p: Project, test: str) -> bool:
    """Whether the test is in a test folder at the top of its project."""
    w = p.owner(test)
    local = relative(test, w.dir)
    return "/" in local and p.test(join(w.dir, local.split("/")[0], "x.py"))
