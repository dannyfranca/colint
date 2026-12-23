import os
import tomllib
from dataclasses import dataclass, field, replace

from .globs import compiled, matches

RULES = (
    "directory-visibility",
    "placement",
    "orphan",
    "cycle",
    "workspace-cycle",
    "dependency",
    "development-import",
    "layer",
    "application-isolation",
    "unresolved",
    "parse",
    "unused-exception",
    "unused-override",
)
# An exception accepts one import or one file. These rules report neither.
UNEXCEPTIONAL = ("parse", "unused-exception", "unused-override")
TABLE = "colint-py"
STANDALONE = ("colint-py.toml", ".colint-py.toml")

TESTS = ["**/test_*.py", "**/*_test.py", "**/conftest.py", "**/tests/**"]
# A package can be named `docs` or `test` and hold production code, so these
# patterns apply only to the top folder of a project.
PROJECT_TESTS = ["test/**"]
PROJECT_DEVELOPMENT = [
    "{scripts,docs,doc,docs_src,examples,example,benchmarks}/**",
    "{setup,noxfile}.py",
]
# A tool or a server starts these files by their names, so no module imports them.
TOOL_ENTRYPOINTS = [
    "**/test_*.py",
    "**/*_test.py",
    "**/conftest.py",
    "**/{setup,noxfile,asgi,wsgi}.py",
    "**/{docs,doc}/**/conf.py",
]

LISTS = ("entrypoints", "tool-entrypoints", "generated", "tests", "development", "source-roots")
GROUPS = ("workspaces", "boundaries", "layers", "layer-imports")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    entrypoints: list[str] = field(default_factory=list)
    generated: list[str] = field(default_factory=list)
    source_roots: list[str] = field(default_factory=list)
    tool_entrypoints: list[str] | None = None
    tests: list[str] | None = None
    development: list[str] | None = None


@dataclass(frozen=True)
class Override:
    files: list[str]
    name: str | None = None
    targets: list[str] | None = None
    rules: dict[str, str] = field(default_factory=dict)
    lists: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class ExceptionEntry:
    rule: str
    from_: str
    to: str
    reason: str


@dataclass(frozen=True)
class Config:
    settings: Settings = field(default_factory=Settings)
    rules: dict[str, str] = field(default_factory=dict)
    ignore: list[str] = field(default_factory=list)
    external: list[str] = field(default_factory=list)
    applications: list[str] = field(default_factory=list)
    workspaces: dict[str, list[str]] = field(default_factory=dict)
    boundaries: dict[str, list[str]] = field(default_factory=dict)
    layers: dict[str, list[str]] = field(default_factory=dict)
    layer_imports: dict[str, list[str]] = field(default_factory=dict)
    overrides: list[Override] = field(default_factory=list)
    exceptions: list[ExceptionEntry] = field(default_factory=list)


def _attr(key: str) -> str:
    return key.replace("-", "_")


def _table(value, at: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{at} must be a table")
    return value


def _known(value: dict, keys, at: str):
    for key in value:
        if key not in keys:
            raise ConfigError(f"Unknown setting {at + '.' if at else ''}{key}")


def _text(value, at: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{at} must be a string that is not empty")
    return value


def _list(value, at: str) -> list[str]:
    if not isinstance(value, list):
        raise ConfigError(f"{at} must be a list of strings")
    return [_text(x, at) for x in value]


def _globs(value, at: str) -> list[str]:
    out = _list(value, at)
    for pattern in out:
        try:
            compiled(pattern)
        except ValueError as err:
            raise ConfigError(f"{at}: {err}") from err
    return out


def _rules(value, at: str) -> dict[str, str]:
    for rule, state in _table(value, at).items():
        if rule not in RULES:
            raise ConfigError(f"Unknown rule {at}.{rule}")
        if state not in ("off", "error"):
            raise ConfigError(f'{at}.{rule} must be "off" or "error"')
    return dict(value)


def _override(value, index: int) -> Override:
    at = f"overrides[{index}]"
    _known(_table(value, at), ("name", "files", "targets", "rules", *LISTS), at)
    if not value.get("files"):
        raise ConfigError(f"{at}.files must name at least one pattern")
    override = Override(
        files=_globs(value["files"], at + ".files"),
        name=_text(value["name"], at + ".name") if "name" in value else None,
        targets=_globs(value["targets"], at + ".targets") if "targets" in value else None,
        rules=_rules(value.get("rules", {}), at + ".rules"),
        lists={_attr(k): _globs(value[k], f"{at}.{k}") for k in LISTS if k in value},
    )
    if override.targets and override.lists:
        label = override.name or ", ".join(override.files)
        raise ConfigError(f"Override {label} with targets can change only rules")
    return override


def _exception(value, index: int) -> ExceptionEntry:
    at = f"exceptions[{index}]"
    _known(_table(value, at), ("rule", "from", "to", "reason"), at)
    rule, source, target, reason = (
        _text(value.get(k), f"{at}.{k}") for k in ("rule", "from", "to", "reason")
    )
    if rule not in RULES or rule in UNEXCEPTIONAL:
        raise ConfigError("Invalid exception " + rule)
    _globs([source, target], at)
    return ExceptionEntry(rule, source, target, reason)


def parse_config(data: dict) -> Config:
    keys = ("rules", "ignore", "external", "applications", "overrides", "exceptions")
    _known(_table(data, TABLE), (*keys, *GROUPS, *LISTS), "")
    for key in ("overrides", "exceptions"):
        if not isinstance(data.get(key, []), list):
            raise ConfigError(f"{key} must be a list of tables")
    groups = {
        _attr(k): {n: _globs(v, f"{k}.{n}") for n, v in _table(data.get(k, {}), k).items()}
        for k in GROUPS
    }
    cfg = Config(
        settings=Settings(**{_attr(k): _globs(data[k], k) for k in LISTS if k in data}),
        rules=_rules(data.get("rules", {}), "rules"),
        ignore=_globs(data.get("ignore", []), "ignore"),
        external=_globs(data.get("external", []), "external"),
        applications=_list(data.get("applications", []), "applications"),
        overrides=[_override(o, i) for i, o in enumerate(data.get("overrides", []))],
        exceptions=[_exception(e, i) for i, e in enumerate(data.get("exceptions", []))],
        **groups,
    )
    for role in cfg.applications:
        if role not in cfg.workspaces:
            raise ConfigError("Unknown application role " + role)
    for names, policy in (
        (cfg.workspaces, cfg.boundaries),
        (cfg.layers, cfg.layer_imports),
    ):
        for source, targets in policy.items():
            for name in (source, *targets):
                if name not in names:
                    raise ConfigError("Unknown group " + name)
    return cfg


def config_path(root: str, filename: str | None = None) -> str | None:
    if filename:
        return os.path.abspath(filename)
    for name in (*STANDALONE, "pyproject.toml"):
        path = os.path.join(root, name)
        if os.path.exists(path):
            return path
    return None


def load_config(root: str, filename: str | None = None) -> Config:
    path = config_path(root, filename)
    if not path:
        return Config()
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
        if os.path.basename(path) == "pyproject.toml":
            data = _table(data.get("tool", {}), "tool").get(TABLE, {})
        return parse_config(data)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, ConfigError) as err:
        raise ConfigError(f"Cannot load policy {path}. {err}") from err


def settings_for(file: str, cfg: Config) -> Settings:
    settings = cfg.settings
    for o in cfg.overrides:
        if o.lists and matches(file, o.files):
            settings = replace(
                settings,
                **{k: [*(getattr(settings, k) or []), *v] for k, v in o.lists.items()},
            )
    return settings


def rule_for(
    rule: str, file: str, cfg: Config, target: str | None = None, spec: str | None = None
) -> tuple[str | None, int | None]:
    """The state of a rule, and the index of the override that decides it.

    An override with targets lets two owners split the findings of one file by
    the module that each finding reaches.
    """
    state, override = cfg.rules.get(rule), None
    for index, o in enumerate(cfg.overrides):
        if (
            rule in o.rules
            and matches(file, o.files)
            and (
                not o.targets
                or matches(target or file, o.targets)
                or (spec is not None and matches(spec, o.targets))
            )
        ):
            state, override = o.rules[rule], index
    return state, override
