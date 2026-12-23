import pytest

from colint_py.parser import Parsed


def test_updates_one_file(misplaced):
    session = misplaced.session()
    assert len(session.check()) == 2
    misplaced.write({"app/report/view.py": "", "app/pay/__init__.py": "from . import card\n"})
    session.update(["app/report/view.py", "app/pay/__init__.py"])
    assert session.check() == []


def test_refuses_an_update_with_a_new_file(misplaced):
    session = misplaced.session()
    with pytest.raises(ValueError, match="Start a new session"):
        session.update(["app/new.py"])


def test_restores_a_parsed_file(repo):
    repo.write(
        {
            "a/__init__.py": "from .b import c as d\nimport os\n__all__ = ['b']\n__path__ = []\n",
            "a/b.py": "x = (\n",
            "c.py": "print(__file__, 'a.b')\nif __name__ == '__main__': pass\n",
        }
    )
    for entry in repo.session().entries.values():
        assert Parsed.load(entry.parsed.dump()) == entry.parsed


def test_reads_the_git_inventory(repo):
    repo.write(
        {
            ".gitignore": "ignored.py\n",
            "ignored.py": "",
            "tracked.py": "",
            "gone.py": "",
            ".venv/lib/x.py": "",
            "app/é.py": "",
        }
    ).commit()
    (repo.root / "gone.py").unlink()
    (repo.root / "link.py").symlink_to("tracked.py")
    repo.write({"new.py": ""})
    assert repo.session().project.files == ["app/é.py", "new.py", "tracked.py"]
