import subprocess
from pathlib import Path

import pytest

from colint_py.config import parse_config
from colint_py.session import Session


class Repo:
    """A small project on the disk."""

    def __init__(self, root: Path):
        self.root = root

    def write(self, files: dict[str, str]) -> "Repo":
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return self

    def git(self, *args: str) -> str:
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
        command = ["git", *identity, *args]
        return subprocess.run(
            command, cwd=self.root, check=True, capture_output=True, text=True
        ).stdout

    def commit(self) -> "Repo":
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "first")
        return self

    def session(self, **policy) -> Session:
        data = {k.replace("_", "-"): v for k, v in policy.items()}
        return Session(str(self.root), parse_config(data))

    def findings(self, *rules: str, **policy) -> list[tuple]:
        """The findings of the given rules as (rule, file, target or destination)."""
        return [
            (f.rule, f.file, f.destination or f.target)
            for f in self.session(**policy).check()
            if not rules or f.rule in rules
        ]

    def edges(self, source: str, **policy) -> list[str | None]:
        return [e.target for e in self.session(**policy).graphs.edges if e.source == source]


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


# `card` lives in `pay`, but only `report` uses it.
MISPLACED = {
    "app/__init__.py": "",
    "app/pay/__init__.py": "",
    "app/pay/card.py": "",
    "app/report/__init__.py": "",
    "app/report/view.py": "from app.pay import card\n",
    "app/__main__.py": "from app.report import view\n",
}


@pytest.fixture
def misplaced(repo: Repo) -> Repo:
    return repo.write(MISPLACED)
