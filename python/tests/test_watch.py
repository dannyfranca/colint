import pytest

from colint_py import watch as module
from colint_py.config import load_config
from colint_py.session import Session


class Stop(BaseException):
    pass


def test_checks_again_after_each_change(repo, monkeypatch, capsys):
    root = str(repo.root)
    repo.write({"app/__init__.py": "", "app/__main__.py": "from app import a\n", "app/a.py": ""})
    steps = iter(
        [
            {},
            {"app/a.py": "import app.b\n"},
            {"app/b.py": ""},
            {"colint-py.toml": "rulez = 1\n"},
            {"colint-py.toml": 'rules = { orphan = "off" }\n'},
            {"app/__main__.py": "# no import\n"},
            {"notes.txt": "a new file\n"},
        ]
    )
    seen, started = [], []

    def sleep(_):
        files = next(steps, None)
        if files is None:
            raise Stop
        repo.write(files)

    def start():
        cfg = load_config(root)
        started.append(cfg)
        return Session(root, cfg), cfg

    monkeypatch.setattr(module.time, "sleep", sleep)
    with pytest.raises(Stop):
        module.watch(
            str(repo.root / ".colint-py"),
            None,
            start,
            lambda s: seen.append([f.rule for f in s.check()]),
        )
    assert seen == [[], ["unresolved"], [], [], [], []]
    # The first start, the new module, the correct policy and the new file.
    assert len(started) == 4
    assert "Unknown setting rulez" in capsys.readouterr().err
