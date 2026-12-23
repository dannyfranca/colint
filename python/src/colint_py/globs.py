import re
from collections.abc import Iterable
from functools import lru_cache


def _braces(pattern: str) -> list[str]:
    start = pattern.find("{")
    if start < 0:
        return [pattern]
    depth, cuts = 0, [start]
    for i in range(start, len(pattern)):
        c = pattern[i]
        if c == "{":
            depth += 1
        elif c == "," and depth == 1:
            cuts.append(i)
        elif c == "}":
            depth -= 1
            if not depth:
                cuts.append(i)
                parts = [pattern[a + 1 : b] for a, b in zip(cuts, cuts[1:], strict=False)]
                if len(parts) < 2:
                    break
                return [
                    full for p in parts for full in _braces(pattern[:start] + p + pattern[i + 1 :])
                ]
    raise ValueError("Invalid braces in the pattern " + pattern)


def _segment(segment: str) -> str:
    out, i = "", 0
    while i < len(segment):
        c = segment[i]
        i += 1
        if c == "*":
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        elif c == "[" and (end := segment.find("]", i + 1)) > 0:
            body = segment[i:end]
            negated = body[0] in "!^"
            body = re.sub(r"([\\\[\]^&~|])", r"\\\1", body[negated:])
            out += "[" + ("^/" if negated else "") + body + "]"
            i = end + 1
        else:
            out += re.escape(c)
    return out


@lru_cache(maxsize=None)
def compiled(pattern: str) -> re.Pattern[str]:
    options = []
    for text in _braces(pattern.removeprefix("./")):
        parts, out = text.split("/"), ""
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            if part == "**":
                out += ".*" if last else "(?:[^/]+/)*"
            else:
                out += _segment(part) + ("" if last else "/")
        # `tests/**` names the directory and its content, as in other glob tools.
        if out.endswith("/.*"):
            out = out[:-3] + "(?:/.*)?"
        options.append(out)
    return re.compile("(?:" + "|".join(options) + r")\Z", re.S)


def matches(path: str, patterns: Iterable[str] | None) -> bool:
    return any(compiled(p).match(path) for p in patterns or ())
