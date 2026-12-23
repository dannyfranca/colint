import os

import pytest

from colint_py.cli import run
from colint_py.config import load_config
from colint_py.session import Session
from colint_py.staged import staged


@pytest.fixture
def check(repo):
    def call(config=None) -> list[tuple[str, str]]:
        def inner(snapshot, path):
            cfg = load_config(snapshot, path)
            found = Session(snapshot, cfg, checkout=str(repo.root)).check()
            return [(f.rule, f.file) for f in found]

        return staged(str(repo.root), config, inner)

    return call


def test_checks_the_index_and_not_the_working_tree(repo, check):
    repo.write({"app/__main__.py": "from app import a\n", "app/a.py": ""}).commit()
    repo.write({"app/a.py": "from app import gone\nx = (\n", "app/loose.py": ""})
    assert check() == []
    repo.git("add", "-A")
    assert check() == [("parse", "app/a.py"), ("orphan", "app/loose.py")]


def test_reads_the_staged_policy(repo, check):
    repo.write({"loose.py": "", "colint-py.toml": 'entrypoints = ["loose.py"]\n'}).commit()
    repo.write({"colint-py.toml": ""})
    assert check() == []
    assert check(str(repo.root / "colint-py.toml")) == []


def test_accepts_a_module_that_only_a_build_creates(repo, check):
    repo.write(
        {
            ".gitignore": "app/built.py\n",
            "app/__init__.py": "",
            "app/built.py": "",
            "app/__main__.py": "from app import built\nimport app.built\n",
        }
    ).commit()
    assert check() == []


def test_follows_a_staged_link_to_the_staged_file(repo, check):
    repo.write({"real/pyproject.toml": '[project]\nname = "one"\n', "lib/a.py": ""})
    (repo.root / "lib/pyproject.toml").symlink_to("../real/pyproject.toml")
    (repo.root / "real/pyproject.toml").write_text('[project]\nname = "two"\n')
    repo.write({"real/pyproject.toml": "[project]\n"}).commit()
    repo.write({"real/pyproject.toml": "not toml"})
    assert check() == [("orphan", "lib/a.py")]


def test_refuses_a_folder_below_the_repository(repo, capsys):
    repo.write({"lib/a.py": ""}).commit()
    assert run(["--staged", "--root", str(repo.root / "lib")]) == 2
    assert "Use the repository root for --staged." in capsys.readouterr().err


def test_removes_each_snapshot(repo, check, tmp_path_factory, monkeypatch):
    top = tmp_path_factory.mktemp("snapshots")
    monkeypatch.setattr("tempfile.tempdir", str(top))
    (top / "colint-py-index-999999999-old").mkdir()
    (top / f"colint-py-index-{os.getppid()}-busy").mkdir()
    repo.write({"a.py": ""}).commit()
    check()
    assert [p.name for p in top.iterdir()] == [f"colint-py-index-{os.getppid()}-busy"]
