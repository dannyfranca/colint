import json
import os
import sys
from collections import defaultdict
from dataclasses import dataclass, field, replace

from .analysis import Finding, Graphs, Use, module_graph
from .cycles import cyclic
from .paths import basename, dirname, join, parents, relative
from .resolver import Edge
from .session import Report, Session
from .subjects import subjects

ROUNDS = 64


@dataclass(frozen=True)
class Move:
    source: str
    target: str
    # The module that a test follows.
    subject: str | None = None

    def dump(self) -> dict:
        out = {"from": self.source, "to": self.target}
        return {**out, "subject": self.subject} if self.subject else out


@dataclass(frozen=True)
class Risk:
    """A move that the planner does not make. No files means the whole plan."""

    message: str
    files: tuple[str, ...] = ()

    def dump(self) -> dict:
        return {"message": self.message, "files": list(self.files)}


@dataclass
class Plan:
    before: Report
    after: Report
    moves: list[Move]
    updates: list[dict]
    stable: bool
    rounds: int
    risks: list[Risk]
    tree: dict[str, str]
    graph: list[tuple[str, str, int]] = field(default_factory=list)

    def dump(self) -> dict:
        return {
            **vars(self),
            "before": self.before.dump(),
            "after": self.after.dump(),
            "moves": [m.dump() for m in self.moves],
            "risks": [r.dump() for r in self.risks],
        }


class Planner:
    def __init__(self, session: Session):
        self.session = session
        self.p = session.project
        self.g = session.graphs
        self.risks: dict[str, Risk] = {}
        self.tests = subjects(session)
        located = {f for f, e in session.entries.items() if e.parsed.located}
        # Exceptions and disabled rules hide findings, not the missing graph
        # information, so the hazards come from the graph.
        self.suspect = {
            *cyclic(module_graph(self.g.edges)),
            *(e.source for e in self.g.edges if not e.external and not e.target),
            *(i.file for i in self.g.issues),
            *located,
        }

    def risk(self, message: str, files: tuple[str, ...] = ()):
        self.risks[message] = Risk(message, files)

    def blocked(self, to: str) -> bool:
        """Whether a file, a folder or an earlier name holds the destination."""
        module = to.removesuffix(".py")
        # Git ignores some files that still block a move on the disk.
        disk = os.path.join(self.p.root, to)
        if to in self.p.paths or os.path.lexists(disk) or module in self.p.folders:
            return True
        if dirname(to) in self.p.source_roots(self.p.owner(to)) and (
            basename(module) in sys.stdlib_module_names
        ):
            return True
        return any(
            d in self.p.paths or os.path.isfile(os.path.join(self.p.root, d))
            for d in parents(dirname(to))
        )

    def follows(self, test: str, to: str) -> bool:
        """Whether a test can move and keep its fixtures and its package."""

        def scope(file: str) -> tuple:
            above = list(parents(dirname(file)))
            return (
                [d for d in above if join(d, "conftest.py") in self.p.sources],
                dirname(file) in self.p.packages,
            )

        return (
            test not in self.suspect
            and self.p.owner(to) is self.p.owner(test)
            and self.p.test(to)
            and not self.p.generated(to)
            and not self.p.fixed(to)
            and scope(test) == scope(to)
        )

    def run(self) -> Plan:
        before = after = self.session.report()
        positions = {f: f for f in self.p.files}
        history: set[str] = set()
        stable, rounds = False, 0
        while rounds < ROUNDS:
            proposed = self.advance(after.findings, positions)
            if proposed == positions:
                stable = True
                break
            key = json.dumps(list(proposed.values()))
            if key in history:
                self.risk("Repeated placement state. Review unresolved moves.")
                break
            history.add(key)
            positions = proposed
            after = self.simulate(positions)
            rounds += 1
        if not stable:
            self.risk("Simulation did not converge. Review the last proposed tree.")
        return Plan(
            before,
            after,
            [Move(a, b, self.tests.get(a)) for a, b in positions.items() if a != b],
            self.updates(positions),
            stable,
            rounds,
            list(self.risks.values()),
            positions,
            [(e.source, e.target, e.line) for e in self.g.edges if e.target],
        )

    def advance(self, findings: list[Finding], positions: dict[str, str]) -> dict[str, str]:
        """The positions after one round of the placement advice."""
        p = self.p
        origin = {at: f for f, at in positions.items()}
        proposed = dict(positions)
        wanted: dict[str, list[str]] = defaultdict(list)
        for finding in findings:
            to, id = finding.destination, origin.get(finding.file)
            if not to or not id:
                continue
            if (
                id in self.suspect
                or p.owner(finding.file) is not p.owner(to)
                or p.generated(to)
                or p.fixed(to)
                or p.test(to) != p.test(finding.file)
            ):
                self.risk(
                    f"Review the scope or fixed inputs of {id} before moving to {to}",
                    (id,),
                )
            elif to in origin or (self.blocked(to) and to != id):
                self.risk(f"Occupied destination {to} for {id}", (id,))
            else:
                wanted[to].append(id)
        for to, ids in wanted.items():
            if len(ids) > 1:
                self.risk(f"Collision at {to} for {', '.join(ids)}", tuple(ids))
            else:
                proposed[ids[0]] = to
        for test, subject in self.tests.items():
            at = proposed[subject]
            local = relative(test, dirname(subject))
            to = join(dirname(at), local)
            if to == positions[test] or not (to == test or self.follows(test, to)):
                continue
            taken = {f for f, x in proposed.items() if x == to and f != test}
            if taken or (to != test and self.blocked(to)):
                self.risk(f"Occupied destination {to} for {test} of {subject}", (subject, test))
                proposed[subject], proposed[test] = positions[subject], positions[test]
            else:
                proposed[test] = to
        return proposed

    def simulate(self, positions: dict[str, str]) -> Report:
        def at(file: str) -> str:
            return positions.get(file, file)

        def edge(e: Edge) -> Edge:
            return replace(e, source=at(e.source), target=e.target and at(e.target))

        def use(u: Use) -> Use:
            return replace(u, source=at(u.source), target=at(u.target))

        moves = {a: b for a, b in positions.items() if a != b}
        graphs = Graphs(
            [edge(e) for e in self.g.edges],
            [use(u) for u in self.g.uses],
            [replace(i, file=at(i.file)) for i in self.g.issues],
            {at(f) for f in self.g.scripts},
        )
        return self.session.report(self.p.moved(moves), graphs)

    def updates(self, positions: dict[str, str]) -> list[dict]:
        """The imports and patch strings that the moves make wrong."""
        out = []
        named = [u for u in self.g.uses if u.kind == "patch"]
        for x in [*self.g.edges, *named]:
            if not x.target:
                continue
            source, target = positions[x.source], positions.get(x.target, x.target)
            spec = x.text if isinstance(x, Use) else x.spec
            if spec.startswith("."):
                before = os.path.relpath(x.target, dirname(x.source))
                changed = before != os.path.relpath(target, dirname(source))
            else:
                changed = target != x.target
            if changed:
                out.append(
                    {
                        "file": x.source,
                        "line": x.line,
                        "spec": spec,
                        "source": source,
                        "target": target,
                    }
                )
        return out


def plan(session: Session) -> Plan:
    return Planner(session).run()
