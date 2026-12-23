import json
from collections import Counter
from dataclasses import dataclass

from .paths import inside

# An agent reads the output, and its tools cut a longer text without a notice.
PAGE = 7950
MARGIN = 320


@dataclass
class View:
    """The filters and the format of the printed findings."""

    report: str
    json: bool = False
    all: bool = False
    limit: int = 10
    cursor: int = 0
    rule: str | None = None
    workspace: str | None = None
    path: str | None = None
    id: str | None = None

    def selects(self, f: dict) -> bool:
        return (
            (not self.rule or f["rule"] == self.rule)
            and (not self.workspace or f["workspace"] == self.workspace)
            and (not self.path or inside(f["file"], self.path))
            and (not self.id or f["id"] == self.id)
        )


def size(text: str) -> int:
    return len(text.encode("utf-8", "surrogateescape"))


def bounded(lines: list[str], budget: int | None) -> list[str]:
    page: list[str] = []
    used = 0
    for line in lines:
        used += size(line) + 1
        if budget is not None and used > budget:
            break
        page.append(line)
    return page


def lines(f: dict) -> list[str]:
    target = f" → {f['target']}" if f.get("target") else ""
    out = [f"{f['id']} {f['rule']} {f['file']}:{f['line']}{target}", f["message"]]
    if f.get("destination"):
        out.append("Suggested location " + f["destination"])
    if f.get("consumers"):
        out.append("Consumers " + ", ".join(f["consumers"]))
    if f.get("cycle"):
        out.append(" → ".join(f["cycle"]))
    return out


def _page(view: View, found: list[dict], used: int) -> list[dict]:
    if view.all:
        return found
    page: list[dict] = []
    for f in found[: view.limit]:
        used += size(json.dumps(f) if view.json else "\n".join(lines(f))) + 2
        if used > PAGE:
            if not page:
                message = f"Large finding. Use explain {f['id']} --all for full evidence."
                short = {k: f[k] for k in ("id", "rule", "line")}
                page.append({**short, "file": f["file"][:300], "message": message})
            break
        page.append(f)
    return page


def show(view: View, report: dict, info: dict | None = None, reserve: int = 0) -> str | None:
    """The text for one page of findings, or None if the requested ID is unknown."""
    info = info or {}
    start = 0 if view.id else view.cursor
    found = [f for f in report["findings"] if view.selects(f)]
    if view.id and not found:
        return None
    counts = dict(Counter(f["rule"] for f in found))
    meta = {
        **info,
        "files": report["files"],
        "total": len(report["findings"]),
        "matching": len(found),
        "counts": counts,
        "report": view.report,
    }
    page = _page(view, found[start:], size(json.dumps(meta)) + MARGIN + reserve)
    end = start + len(page)
    more = end if end < len(found) else None
    if view.json:
        return json.dumps({**meta, "findings": page, "next": more})
    out = [
        f"{meta['total']} errors in {meta['files']} files scanned. {len(found)} match.",
        " | ".join(f"{rule} {n}" for rule, n in counts.items()),
        *(line for f in page for line in lines(f)),
        *(f"{k} {str(v).lower() if isinstance(v, bool) else v}" for k, v in info.items()),
        "Report " + view.report,
    ]
    if more is not None and page:
        out.append(
            f"Next cursor {more}. Run colint-py list with the same filters and --cursor {more}."
        )
    return "\n".join(line for line in out if line)
