from collections.abc import Callable, Iterable

Graph = dict[str, dict[str, None]]


def link(graph: Graph, a: str, b: str):
    graph.setdefault(a, {})[b] = None


def components(graph: Graph) -> list[list[str]]:
    """The strongly connected components that contain a cycle."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    held: set[str] = set()
    stack: list[str] = []
    found: list[list[str]] = []
    for start in graph:
        if start in index:
            continue
        work = []

        def enter(at: str, work=work):
            index[at] = low[at] = len(index)
            stack.append(at)
            held.add(at)
            work.append((at, iter(graph.get(at, ()))))

        enter(start)
        while work:
            at, targets = work[-1]
            for to in targets:
                if to not in index:
                    enter(to)
                    break
                if to in held:
                    low[at] = min(low[at], index[to])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[at])
                if low[at] != index[at]:
                    continue
                cut = stack.index(at)
                component = stack[cut:]
                del stack[cut:]
                held.difference_update(component)
                if len(component) > 1 or at in graph.get(at, ()):
                    found.append(component)
    return found


def cyclic(graph: Graph) -> set[str]:
    return {f for c in components(graph) for f in c}


def cycles(
    graph: Graph, exempt: Callable[[str, str], bool] = lambda a, b: False
) -> Iterable[list[str]]:
    graph = {a: dict(targets) for a, targets in graph.items()}
    # A witness that crosses an excepted edge hides other cycles in the same
    # component, so excepted edges leave the graph before the witness search.
    for component in components(graph):
        members = set(component)
        for a in component:
            for b in list(graph.get(a, ())):
                if b in members and exempt(a, b):
                    del graph[a][b]
    visited: set[str] = set()
    for start in graph:
        if start in visited:
            continue
        visited.add(start)
        active, stack = {start: 0}, [(start, iter(graph[start]))]
        while stack:
            at, targets = stack[-1]
            to = next(targets, None)
            if to is None:
                del active[at]
                stack.pop()
            elif to in active:
                yield [*(s[0] for s in stack[active[to] :]), to]
            elif to not in visited:
                visited.add(to)
                active[to] = len(stack)
                stack.append((to, iter(graph.get(to, ()))))
