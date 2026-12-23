import re
import tomllib
from dataclasses import dataclass, field

from .paths import dirname, join

REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _names(requirements) -> set[str]:
    if not isinstance(requirements, list):
        return set()
    found = (REQUIREMENT.match(r) for r in requirements if isinstance(r, str))
    return {normalized(m[1]) for m in found if m}


def _table(value, *keys: str) -> dict:
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value if isinstance(value, dict) else {}


def _strings(value) -> list[str]:
    value = [value] if isinstance(value, str) else value
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


@dataclass
class Manifest:
    """The parts of `pyproject.toml` that name modules, folders and dependencies."""

    name: str | None = None
    # A manifest with only tool settings cannot declare a dependency.
    declares: bool = False
    dynamic: bool = False
    dependencies: set[str] = field(default_factory=set)
    development: set[str] = field(default_factory=set)
    objects: list[str] = field(default_factory=list)
    roots: list[str] = field(default_factory=list)
    generated: list[str] = field(default_factory=list)


def _roots(tool: dict) -> list[str]:
    setuptools = _table(tool, "setuptools")
    folders = [
        *_strings(_table(tool, "pytest", "ini_options").get("pythonpath")),
        *_strings(_table(tool, "pytest").get("pythonpath")),
        *_strings(_table(setuptools, "packages", "find").get("where")),
        *_strings(_table(setuptools, "package-dir").get("")),
        *_strings(_table(tool, "uv", "build-backend").get("module-root")),
        *_strings(_table(tool, "maturin").get("python-source")),
    ]
    for package in _strings(_table(tool, "hatch", "build", "targets", "wheel").get("packages")):
        folders.append(dirname(package))
    packages = _table(tool, "poetry").get("packages")
    for package in packages if isinstance(packages, list) else []:
        if isinstance(package, dict):
            folders += _strings(package.get("from"))
    return list(dict.fromkeys(join(f) for f in folders))


def read_manifest(source: str) -> Manifest:
    data = tomllib.loads(source)
    project, tool = _table(data, "project"), _table(data, "tool")
    poetry = _table(tool, "poetry")
    name = project.get("name") or poetry.get("name")
    groups = _table(data, "dependency-groups")
    out = Manifest(
        name=name if isinstance(name, str) else None,
        declares="project" in data or "poetry" in tool,
        dynamic="dependencies" in _strings(project.get("dynamic")),
        dependencies=_names(project.get("dependencies"))
        | {normalized(n) for n in _table(poetry, "dependencies")},
        development=_names(_table(tool, "uv").get("dev-dependencies"))
        | {normalized(n) for n in _table(poetry, "dev-dependencies")},
        roots=_roots(tool),
    )
    for extra in _table(project, "optional-dependencies").values():
        out.dependencies |= _names(extra)
    for group in groups.values():
        out.development |= _names(group)
    for group in _table(poetry, "group"):
        dependencies = _table(poetry, "group", group, "dependencies")
        out.development |= {normalized(n) for n in dependencies}
    points = [
        _table(project, "scripts"),
        _table(project, "gui-scripts"),
        *(g for g in _table(project, "entry-points").values() if isinstance(g, dict)),
        _table(poetry, "scripts"),
        *(g for g in _table(poetry, "plugins").values() if isinstance(g, dict)),
    ]
    out.objects = [v for table in points for v in table.values() if isinstance(v, str)]
    vcs, scm = _table(tool, "hatch", "build", "hooks", "vcs"), _table(tool, "setuptools_scm")
    out.generated = [
        join(f)
        for f in (vcs.get("version-file"), scm.get("version_file"), scm.get("write_to"))
        if isinstance(f, str)
    ]
    return out
