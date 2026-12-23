import subprocess
import sys

import pytest

from colint_py.apply import MoveError, check_moves, move, prepare
from colint_py.plan import Move, Risk

# `card` moves from `app/pay` to `app/report`.
TREE = {
    "app/__init__.py": "",
    "app/pay/__init__.py": "RATE = 1\n",
    "app/pay/card.py": "def charge():\n    return 1\n",
    "app/pay/bank.py": "",
    "app/report/__init__.py": "",
}
CARD = Move("app/pay/card.py", "app/report/card.py")


def change(repo, *moves, risks=(), **policy):
    return prepare(repo.session(**policy), list(moves or [CARD]), list(risks))


def applied(repo, *moves, **policy):
    """Makes the moves and proves that each import still reaches its module."""
    before = repo.session(**policy)
    result = prepare(before, list(moves or [CARD]), [])
    move(str(repo.root), result)
    assert check_moves(before, repo.session(**policy), result.moves) == []
    return result


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("from app.pay import card\n", "from app.report import card\n"),
        ("from app.pay import card as c\n", "from app.report import card as c\n"),
        ("from app.pay.card import charge\n", "from app.report.card import charge\n"),
        ("import app.pay.card as c\n", "import app.report.card as c\n"),
        ("from .pay import card\n", "from .report import card\n"),
        (
            "from .pay.card import (\n    charge,\n)\n",
            "from .report.card import (\n    charge,\n)\n",
        ),
        (
            "import app.pay.card\n\napp.pay.card.charge()\n",
            "import app.report.card\n\napp.report.card.charge()\n",
        ),
        (
            "from app.pay import card, bank\n",
            "from app.report import card\nfrom app.pay import bank\n",
        ),
        (
            "from app.pay import (\n    RATE,\n    bank,\n    card,\n)\n",
            "from app.report import card\nfrom app.pay import (\n    RATE,\n    bank,\n)\n",
        ),
        (
            "def f():\n    from .pay import bank, card\n",
            "def f():\n    from .report import card\n    from .pay import bank\n",
        ),
        (
            "x = 1; from app.pay import bank, card\n",
            "x = 1; from app.report import card; from app.pay import bank\n",
        ),
        ("from app.pay \\\n    import card\n", "from app.report import card\n"),
        (
            "from importlib import import_module\nimport_module('app.pay.card')\n",
            "from importlib import import_module\nimport_module('app.report.card')\n",
        ),
        ("é = 'é'; import app.pay.card as c\n", "é = 'é'; import app.report.card as c\n"),
        ("\ufefffrom app.pay import card\n", "\ufefffrom app.report import card\n"),
        ("from app.pay import card\r\nx = 1\r\n", "from app.report import card\r\nx = 1\r\n"),
        (
            "from app.pay import card, bank\r\n",
            "from app.report import card\r\nfrom app.pay import bank\r\n",
        ),
    ],
)
def test_an_import_follows_the_moved_module(repo, source, expected):
    repo.write(TREE)
    path = repo.root / "app/main.py"
    path.write_bytes(source.encode())
    assert applied(repo).moves == [CARD]
    assert path.read_bytes().decode() == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("from .bank import x\n", "from ..pay.bank import x\n"),
        ("from . import bank\n", "from ..pay import bank\n"),
        ("from .. import report\n", "from .. import report\n"),
        ("from app.pay import bank\n", "from app.pay import bank\n"),
        ("from ..report import view\n", "from . import view\n"),
    ],
)
def test_the_imports_of_a_moved_module_keep_their_targets(repo, source, expected):
    repo.write({**TREE, "app/pay/card.py": source, "app/report/view.py": ""})
    applied(repo)
    assert (repo.root / "app/report/card.py").read_text() == expected


def test_a_patch_string_follows_the_moved_module(repo):
    test = 'from unittest.mock import patch\n\nwith patch("app.pay.card.charge"):\n    pass\n'
    repo.write({**TREE, "tests/test_card.py": test})
    applied(repo)
    text = (repo.root / "tests/test_card.py").read_text()
    assert 'patch("app.report.card.charge")' in text


def test_an_import_of_a_top_level_module_keeps_its_short_name(repo):
    repo.write(
        {
            "app/__init__.py": "",
            "card.py": "",
            "one.py": "import card\n\ncard.x\n",
            "two.py": "import os, card\n",
        }
    )
    applied(repo, Move("card.py", "app/card.py"))
    assert (repo.root / "one.py").read_text() == "from app import card\n\ncard.x\n"
    assert (repo.root / "two.py").read_text() == "import os, app.card as card\n"


def test_a_module_can_move_to_a_source_root(repo):
    repo.write({**TREE, "run.py": "from app.pay import card as c, bank\n"})
    applied(repo, Move("app/pay/card.py", "card.py"))
    assert (repo.root / "run.py").read_text() == "import card as c\nfrom app.pay import bank\n"


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        (
            "from app.pay import (\n    bank,  # why\n    card,\n)\n",
            "comments between its names",
        ),
        ("import app.pay\nfrom app.pay import card\n\napp.pay.card.charge()\n", "as an attribute"),
        ("import app.pay.card\n\napp.pay.RATE\napp.pay.card.charge()\n", "No other import loads"),
        ("import app.pay.card\n\ndef f(app):\n    app.x\n", "different meaning"),
        ("import app . pay . card\n", "not in one piece"),
        ("__import__('app.pay' '.card')\n", "not in one piece"),
        (
            "from importlib import import_module\nimport_module('.card', 'app.pay')\n",
            None,
        ),
        ("# coding: latin-1\nfrom app.pay import card\n", "not UTF-8"),
    ],
)
def test_a_module_stays_if_an_import_has_no_safe_change(repo, source, reason):
    repo.write({**TREE, "app/main.py": source})
    result = change(repo)
    if reason is None:
        assert result.texts == {}
        return
    assert result.moves == []
    assert reason in result.skipped[0].risk
    assert result.edits == []


def test_a_package_that_exports_the_module_by_name_keeps_it(repo):
    repo.write({**TREE, "app/pay/__init__.py": '__all__ = ["card"]\n'})
    assert "exports the module" in change(repo).skipped[0].risk


def test_a_module_and_its_test_stay_together(repo):
    repo.write({**TREE, "app/pay/test_card.py": "from . import card\n"})
    test = Move("app/pay/test_card.py", "app/report/test_card.py", CARD.source)
    risk = Risk("Occupied destination", (test.source,))
    result = change(repo, CARD, test, risks=[risk])
    assert [s.risk for s in result.skipped] == [
        f"Its test {test.source} stays",
        "Occupied destination",
    ]


def test_a_risk_for_the_whole_plan_stops_each_move(repo):
    repo.write(TREE)
    result = change(repo, risks=[Risk("Simulation did not converge.")])
    assert (result.moves, len(result.skipped)) == ([], 1)


def test_a_text_that_names_the_old_place_needs_a_review(repo):
    repo.write(
        {
            **TREE,
            "README.md": "See `app/pay/card.py` and app.pay.card.\nNot my/app/pay/card.py.\n",
            "app/main.py": "from app.pay import card\n\nNAME = 'app.pay.card'\n",
        }
    )
    found = [(r.file, r.line, r.spec) for r in change(repo).reviews]
    assert found == [
        ("app/main.py", 3, "app.pay.card"),
        ("README.md", 1, "app/pay/card.py"),
        ("README.md", 1, "app.pay.card"),
    ]


def test_a_review_gives_the_line_after_the_changes(repo):
    source = "from app.pay import bank, card\n\nNAME = 'app.pay.card'\n"
    repo.write({**TREE, "app/main.py": source})
    result = applied(repo)
    [review] = result.reviews
    assert (review.line, review.path_line) == (3, 4)
    assert (
        "app.pay.card" in (repo.root / "app/main.py").read_text().splitlines()[review.path_line - 1]
    )


def test_a_quoted_file_name_needs_a_review_if_it_identifies_the_module(repo):
    tests = "from pathlib import Path\n\nSOURCE = Path('app/pay')\nCARD = SOURCE / 'card.py'\n"
    repo.write({**TREE, "README.md": 'See "card.py".\n', "tests/test_card.py": tests})
    assert [(r.file, r.line, r.spec) for r in change(repo).reviews] == [
        ("tests/test_card.py", 4, "card.py")
    ]
    repo.write({"app/report/old/card.py": ""})
    assert change(repo).reviews == []


def test_an_import_that_would_reach_a_different_file_keeps_the_module(repo):
    # A script finds the modules beside it first, so the moved `card` would
    # hide the top-level `card`.
    repo.write(
        {
            "card.py": "",
            "app/__init__.py": "",
            "app/card.py": "",
            "tools/run.py": "import card\n",
            "app/main.py": "from app import card\n",
        }
    )
    result = change(repo, Move("app/card.py", "tools/card.py"), development=["tools/**"])
    assert result.moves == []


def test_git_keeps_the_history_of_a_moved_file(repo):
    repo.write({**TREE, "app/main.py": "from app.pay import card\n"}).commit()
    applied(repo)
    assert "R  app/pay/card.py -> app/report/card.py" in repo.git("status", "--short")


def test_a_project_below_the_top_of_the_repository_keeps_its_history(repo):
    repo.write({f"sub/{name}": text for name, text in TREE.items()}).commit()
    below = type(repo)(repo.root / "sub")
    applied(below)
    assert "R  sub/app/pay/card.py -> sub/app/report/card.py" in repo.git("status", "--short")


def test_an_empty_folder_goes_away(repo):
    repo.write({"app/__init__.py": "", "app/pay/deep/card.py": ""})
    applied(repo, Move("app/pay/deep/card.py", "app/card.py"))
    assert not (repo.root / "app/pay").exists()


def test_a_new_file_at_the_destination_stops_the_moves(repo):
    repo.write({**TREE, "app/main.py": "from app.pay import card\n"})
    result = change(repo)
    repo.write({"app/report/card.py": ""})
    with pytest.raises(MoveError, match="occupied"):
        move(str(repo.root), result)
    assert (repo.root / "app/main.py").read_text() == "from app.pay import card\n"


def test_the_program_runs_after_the_moves(repo):
    repo.write(
        {
            **TREE,
            "app/pay/card.py": "from . import RATE\nfrom .bank import fee\n\n"
            "def charge():\n    return RATE + fee()\n",
            "app/pay/bank.py": "def fee():\n    return 2\n",
            "app/__main__.py": "import app.pay.card\nfrom .pay import card, bank\n"
            "from .pay.card import charge\n\n"
            "print(app.pay.card.charge() + card.charge() + charge() + bank.fee())\n",
        }
    )
    assert applied(repo).moves == [CARD]
    done = subprocess.run(
        [sys.executable, "-m", "app"], cwd=repo.root, capture_output=True, text=True, check=True
    )
    assert done.stdout == "11\n"
