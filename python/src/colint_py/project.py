import os
import tomllib
from dataclasses import dataclass
from functools import cached_property

from .config import (
    PROJECT_DEVELOPMENT,
    PROJECT_TESTS,
    TESTS,
    TOOL_ENTRYPOINTS,
    Config,
    ConfigError,
    Settings,
    settings_for,
)
from .globs import matches
from .inventory import inventory, is_source
from .manifest import Manifest, normalized, read_manifest
from .paths import basename, dirname, join, parents, relative
from .visibility import visible

# Python and pytest find these files by their location.
FIXED = {"__init__.py", "__main__.py", "conftest.py", "setup.py", "noxfile.py"}


@dataclass(eq=False)
class Workspace:
    dir: str
    name: str
    manifest: Manifest
    declared: bool
    role: str | None = None

    @property
    def file(self) -> str:
        return join(self.dir, "pyproject.toml")


def group(file: str, groups: dict[str, list[str]]) -> str | None:
    names = [n for n, patterns in groups.items() if matches(file, patterns)]
    if len(names) > 1:
        raise ConfigError(f"Conflicting groups for {file} in {', '.join(names)}")
    return names[0] if names else None


class Project:
    """The files, projects and policy of one repository."""

    def __init__(
        self, root: str, cfg: Config, tree: "Tree | None" = None, checkout: str | None = None
    ):
        self.root = root
        # A snapshot of the Git index lacks the ignored files, such as the
        # output of a build. The checkout still has them.
        self.checkout = checkout or root
        self.cfg = cfg
        self._settings: dict[str, Settings] = {}
        self._owners: dict[str, Workspace] = {}
        self._roots: dict[str, list[str]] = {}
        self.paths = tree.paths if tree else set(inventory(root, cfg.ignore))
        self.workspaces = tree.workspaces if tree else self._read()
        self.named = {normalized(w.name): w for w in self.workspaces.values() if w.manifest.name}
        self.sources = {p for p in self.paths if is_source(p)}
        for f in self.sources:
            group(f, cfg.layers)
        self.files = sorted(f for f in self.sources if not self.generated(f))
        self.entries: set[str] = set(tree.entries) if tree else set()

    def _read(self) -> dict[str, Workspace]:
        workspaces: dict[str, Workspace] = {}
        names: set[str] = set()
        manifests = {p for p in self.paths if basename(p) == "pyproject.toml"}
        for file in sorted({"pyproject.toml", *manifests}):
            directory, manifest = dirname(file), Manifest()
            if file in manifests:
                try:
                    with open(os.path.join(self.root, file), encoding="utf-8") as f:
                        manifest = read_manifest(f.read())
                except (tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
                    raise ConfigError(f"Cannot read {file}. {err}") from err
            if manifest.name:
                key = normalized(manifest.name)
                if key in names:
                    raise ConfigError("Duplicate project name " + manifest.name)
                names.add(key)
            workspaces[directory] = Workspace(
                directory,
                manifest.name or directory,
                manifest,
                file in manifests,
                group(directory, self.cfg.workspaces),
            )
        return workspaces

    def moved(self, moves: dict[str, str]) -> "Project":
        """The same project after the moves, without a change on the disk."""
        paths = {moves.get(p, p) for p in self.paths}
        return Project(
            self.root, self.cfg, Tree(paths, self.workspaces, self.entries), self.checkout
        )

    @cached_property
    def packages(self) -> set[str]:
        """The directories that contain an `__init__.py` file."""
        return {dirname(f) for f in self.sources if basename(f) == "__init__.py"}

    @cached_property
    def folders(self) -> set[str]:
        """The directories that contain a Python file at any depth."""
        out: set[str] = set()
        for f in self.sources:
            for d in parents(dirname(f)):
                if d in out:
                    break
                out.add(d)
        return out

    def settings(self, file: str) -> Settings:
        found = self._settings.get(file)
        if not found:
            found = self._settings[file] = settings_for(file, self.cfg)
        return found

    def owner(self, file: str) -> Workspace:
        directory = dirname(file)
        found = self._owners.get(directory)
        if not found:
            found = next(self.workspaces[d] for d in parents(directory) if d in self.workspaces)
            self._owners[directory] = found
        return found

    def source_roots(self, w: Workspace) -> list[str]:
        """The source roots inside one project, in search order."""
        found = self._roots.get(w.dir)
        if found is None:
            settings = self.settings(join(w.dir, "pyproject.toml"))
            configured = [
                d for d in self.matching(settings.source_roots) if self.owner(join(d, "x.py")) is w
            ]
            detected = [join(w.dir, r) for r in (*w.manifest.roots, "src")]
            found = [d for d in (*configured, *detected, w.dir) if d in self.folders]
            self._roots[w.dir] = found = list(dict.fromkeys(found))
        return found

    def matching(self, patterns: list[str]) -> list[str]:
        """The folders that match, in the order of the patterns."""
        plain = [join(x) for x in patterns]
        return sorted(
            (d for d in self.folders if matches(d, plain)),
            key=lambda d: (next(i for i, x in enumerate(plain) if matches(d, [x])), d),
        )

    def _local(self, file: str) -> str:
        return relative(file, self.owner(file).dir)

    def generated(self, file: str) -> bool:
        return matches(file, self.settings(file).generated)

    def test(self, file: str) -> bool:
        if self.cfg.settings.tests is None and (
            matches(file, TESTS) or matches(self._local(file), PROJECT_TESTS)
        ):
            return True
        return matches(file, self.settings(file).tests)

    def dev(self, file: str) -> bool:
        if self.cfg.settings.development is None and matches(
            self._local(file), PROJECT_DEVELOPMENT
        ):
            return True
        return self.test(file) or matches(file, self.settings(file).development)

    def tool_entry(self, file: str) -> bool:
        """A tool starts the file by its name. Unlike an entry point, the file can move."""
        if self.cfg.settings.tool_entrypoints is None and matches(file, TOOL_ENTRYPOINTS):
            return True
        return matches(file, self.settings(file).tool_entrypoints)

    def fixed(self, file: str) -> bool:
        return (
            basename(file) in FIXED
            or file in self.entries
            or matches(file, self.settings(file).entrypoints)
        )

    def basedir(self, file: str) -> str:
        """The directory that Python or pytest adds to `sys.path` for a file."""
        directory = dirname(file)
        while directory in self.packages and directory != ".":
            directory = dirname(directory)
        return directory

    def sees(self, source: str, target: str) -> bool:
        # Tests, scripts and docs stay outside the package that they use, so
        # the package tree says nothing about what they can import.
        return self.dev(source) or visible(source, target)


@dataclass
class Tree:
    paths: set[str]
    workspaces: dict[str, Workspace]
    entries: set[str]
