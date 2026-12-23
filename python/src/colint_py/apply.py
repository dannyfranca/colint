import os
from dataclasses import dataclass, field, replace

from .git import GitError, git, names
from .mentions import mentions
from .names import Moved
from .parser import Parsed, parse
from .paths import basename, dirname, inside, relative
from .plan import Move, Risk
from .resolver import Edge, Resolver
from .rewrite import Edit, Review, rewrite, settle
from .session import Session

BATCH = 500


class MoveError(Exception):
    pass


@dataclass(frozen=True)
class Skip:
    move: Move
    risk: str

    def dump(self) -> dict:
        return {**self.move.dump(), "risk": self.risk}


@dataclass
class Changed:
    """An import that does not reach the same module as before the moves."""

    path: str
    line: int
    column: int
    spec: str
    expected: str | None
    actual: str | None
    holds: list[str] = field(default_factory=list)

    def dump(self) -> dict:
        return {k: v for k, v in vars(self).items() if k != "holds"}

    def __str__(self) -> str:
        expected = f", not {self.expected}" if self.expected else ""
        return f"{self.spec} reaches {self.actual or 'no file'}{expected}"


@dataclass
class Change:
    """The moves that can continue and the changes that they need."""

    moves: list[Move]
    skipped: list[Skip]
    edits: list[Edit]
    reviews: list[Review]
    texts: dict[str, bytes]


def _reached(resolver: Resolver, file: str, parsed: Parsed) -> list[Edge]:
    """The modules that the imports and the patch strings of a file reach."""
    out = []
    for r in parsed.requests:
        if r.kind != "patch":
            out += resolver.edges(file, r)
            continue
        target = resolver.named(file, r.module)
        if target and target != file:
            out.append(Edge(file, r.module, r.line, r.column, target, kind="patch"))
    return out


def verify(moved: Moved, after: Resolver) -> list[Changed]:
    """Compares the target of each import before and after the moves."""
    origin = {to: f for f, to in moved.moves.items()}
    out = []
    for file, parsed in moved.before.sources.items():
        path = moved.at(file)
        old = [
            replace(e, target=e.target and moved.at(e.target))
            for e in _reached(moved.before, file, parsed)
        ]
        now = after.sources.get(path)
        new = _reached(after, path, now) if now else []
        targets, found = {e.target for e in old}, {e.target for e in new}
        lost = [e for e in old if e.target and e.target not in found]
        extra = [e for e in new if e.target not in targets]
        issue = now is None or (now.issue and not parsed.issue)
        if not (lost or extra or issue):
            continue
        unknown = extra[0].target if len(extra) == 1 else None
        rows = [(e, e.target, unknown) for e in lost] or [(e, None, e.target) for e in extra]
        rows = rows or [(Edge(path, path, 1, 1), path, None)]
        for e, expected, actual in rows:
            names = [origin.get(expected), file if file in moved.moves else None]
            names += [origin.get(x.target) for x in extra]
            # Without a clear cause, no move is safe.
            holds = [n for n in names if n][:1] or list(moved.moves)
            out.append(Changed(path, e.line, e.column, e.spec, expected, actual, holds))
    return out


def _simulated(moved: Moved, texts: dict[str, bytes]) -> Resolver:
    """The imports after the moves, from the new texts in memory."""
    sources = dict(moved.after.sources)
    for file, text in texts.items():
        path = moved.at(file)
        sources[path] = parse(text, basename(path) == "__init__.py")
    return Resolver(moved.after.p, sources)


def _hold(moves: list[Move], held: dict[str, str], skipped: list[Skip]) -> list[Move]:
    """Keeps back a module together with its tests."""
    groups = {m.subject or m.source for m in moves if m.source in held}
    kept = []
    for m in moves:
        group = m.subject or m.source
        if group not in groups:
            kept.append(m)
            continue
        reason = held.get(m.source)
        if not reason and m.subject:
            reason = f"The module {m.subject} stays"
        if not reason:
            test = next(x for x in moves if x.subject == m.source and x.source in held)
            reason = f"Its test {test.source} stays"
        skipped.append(Skip(m, reason))
    return kept


def prepare(session: Session, moves: list[Move], risks: list[Risk]) -> Change:
    """Finds the moves that keep each import correct.

    A move that stays can break a different move, so the check repeats.
    """
    root = session.project.root
    whole = next((r for r in risks if not r.files), None)
    held = {}
    for m in moves:
        risk = whole or next((r for r in risks if m.source in r.files), None)
        if risk:
            held[m.source] = risk.message
        elif os.path.lexists(os.path.join(root, m.target)):
            held[m.source] = "The destination stays occupied"
    skipped: list[Skip] = []
    while True:
        moves = _hold(moves, held, skipped)
        moved = Moved(session, {m.source: m.target for m in moves})
        texts, edits, reviews = rewrite(moved) if moves else ({}, [], [])
        held = {}
        for r in reviews:
            for f in r.holds:
                held.setdefault(f, f"Cannot rewrite {r.file}:{r.line} {r.spec}. {r.reason}")
        if not held and moves:
            for c in verify(moved, _simulated(moved, texts)):
                for f in c.holds:
                    held.setdefault(f, f"Cannot keep the import at {c.path}:{c.line}. {c}")
        if not held:
            reviews += mentions(moved, edits)
            settle(edits, reviews)
            return Change(moves, skipped, edits, reviews, texts)


def _tracked(root: str, files: list[str]) -> set[str]:
    try:
        top = os.path.realpath(os.fsdecode(git(root, "rev-parse", "--show-toplevel")).strip("\n"))
    except (GitError, OSError):
        return set()
    out: set[str] = set()
    for i in range(0, len(files), BATCH):
        listed = git(root, "ls-files", "-z", "--full-name", "--", *files[i : i + BATCH])
        out.update(names(listed))
    # `--full-name` gives paths from the top of the repository.
    below = os.path.relpath(root, top)
    return {relative(f, below) for f in out if inside(f, below)}


def move(root: str, change: Change):
    """Writes the new texts, then moves the files. Git keeps the history."""
    targets: set[str] = set()
    for m in change.moves:
        if not os.path.isfile(os.path.join(root, m.source)):
            raise MoveError(f"Cannot move {m.source}. The file does not exist.")
        if os.path.lexists(os.path.join(root, m.target)) or m.target in targets:
            raise MoveError(f"Cannot move to {m.target}. The path is occupied.")
        targets.add(m.target)
    tracked = _tracked(root, [m.source for m in change.moves])
    for file, text in change.texts.items():
        with open(os.path.join(root, file), "wb") as f:
            f.write(text)
    for m in change.moves:
        os.makedirs(os.path.join(root, dirname(m.target)), exist_ok=True)
        if m.source in tracked:
            git(root, "mv", "--", m.source, m.target)
        else:
            os.rename(os.path.join(root, m.source), os.path.join(root, m.target))
    for m in change.moves:
        directory = dirname(m.source)
        while directory != "." and not os.listdir(os.path.join(root, directory)):
            os.rmdir(os.path.join(root, directory))
            directory = dirname(directory)


def check_moves(before: Session, after: Session, moves: list[Move]) -> list[Changed]:
    """Checks the files on the disk after the moves."""
    return verify(Moved(before, {m.source: m.target for m in moves}), after.resolver)
