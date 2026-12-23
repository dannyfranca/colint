import pytest

from colint_py.plan import plan
from colint_py.subjects import subjects

# `card` lives in `pay`, but only `report` uses it.
MISPLACED = {
    "app/__init__.py": "",
    "app/pay/__init__.py": "",
    "app/pay/card.py": "",
    "app/report/__init__.py": "",
    "app/report/view.py": "from app.pay import card\n",
    "app/__main__.py": "from app.report import view\n",
}


def moves(result):
    return [(m.source, m.target, m.subject) for m in result.moves]


def messages(result):
    return [r.message for r in result.risks]


def test_moves_a_module_to_its_consumers(repo):
    result = plan(repo.write(MISPLACED).session())
    assert moves(result) == [("app/pay/card.py", "app/report/card.py", None)]
    assert result.stable
    assert [f.rule for f in result.before.findings] == ["placement", "directory-visibility"]
    assert result.after.findings == []
    assert result.updates == [
        {
            "file": "app/report/view.py",
            "line": 1,
            "spec": "app.pay.card",
            "source": "app/report/view.py",
            "target": "app/report/card.py",
        }
    ]


def test_moves_a_chain_of_modules_in_rounds(repo):
    files = {**MISPLACED, "app/pay/card.py": "from . import rate\n", "app/pay/rate.py": ""}
    result = plan(repo.write(files).session())
    assert moves(result) == [
        ("app/pay/card.py", "app/report/card.py", None),
        ("app/pay/rate.py", "app/report/rate.py", None),
    ]
    assert result.rounds == 2
    assert [u["spec"] for u in result.updates] == ["app.pay.card"]


def test_moves_the_test_beside_the_module(repo):
    files = {**MISPLACED, "app/pay/test_card.py": "from app.pay import card\n"}
    assert moves(plan(repo.write(files).session()))[1] == (
        "app/pay/test_card.py",
        "app/report/test_card.py",
        "app/pay/card.py",
    )


def test_moves_the_test_in_a_test_folder_beside_the_module(repo):
    files = {**MISPLACED, "app/pay/tests/card_test.py": "from app.pay import card\n"}
    assert moves(plan(repo.write(files).session()))[1] == (
        "app/pay/tests/card_test.py",
        "app/report/tests/card_test.py",
        "app/pay/card.py",
    )


@pytest.mark.parametrize(
    "extra",
    [
        {"tests/test_card.py": "from app.pay import card\n"},
        {
            "app/pay/test_card.py": "from app.pay import card\n",
            "app/pay/conftest.py": "",
        },
        {
            "app/pay/tests/test_card.py": "from app.pay import card\n",
            "app/pay/tests/__init__.py": "",
        },
        {"app/pay/test_card.py": "from app.pay import card\nHERE = __file__\n"},
    ],
    ids=["project tests", "conftest", "test package", "own location"],
)
def test_keeps_a_test_that_depends_on_its_place(repo, extra):
    result = plan(repo.write({**MISPLACED, **extra}).session())
    assert [m.source for m in result.moves] == ["app/pay/card.py"]


def test_pairs_a_test_with_the_only_module_that_it_uses(repo):
    repo.write(
        {
            "app/pay/card.py": "",
            "app/pay/rate.py": "",
            "app/pay/test_charge.py": "from app.pay import card\n",
            "app/pay/test_both.py": "from app.pay import card, rate\n",
            "app/pay/test_patch.py": "patch('app.pay.rate.now')\n",
            "app/pay/test_helper.py": "from app.pay import card\n",
            "app/pay/test_user.py": "from app.pay import test_helper\n",
        }
    )
    assert subjects(repo.session()) == {
        "app/pay/test_charge.py": "app/pay/card.py",
        "app/pay/test_patch.py": "app/pay/rate.py",
    }


@pytest.mark.parametrize(
    "extra",
    [
        {"app/report/card.py": ""},
        {"app/report/card/style.py": ""},
        {"app/report/card.py": "", ".gitignore": "app/report/card.py\n"},
    ],
    ids=["module", "package", "ignored"],
)
def test_reports_an_occupied_destination(repo, extra):
    result = plan(repo.write({**MISPLACED, **extra}).session())
    assert result.moves == []
    assert messages(result) == ["Occupied destination app/report/card.py for app/pay/card.py"]


def test_reports_two_modules_with_one_destination(repo):
    files = {
        **MISPLACED,
        "app/tax/card.py": "",
        "app/report/view.py": "from app.pay import card\nfrom app.tax import card as other\n",
    }
    result = plan(repo.write(files).session())
    assert result.moves == []
    assert messages(result) == [
        "Collision at app/report/card.py for app/pay/card.py, app/tax/card.py"
    ]


@pytest.mark.parametrize(
    "source",
    [
        "from app.report import view\n",
        "import app.gone\nfrom . import missing\n",
        "from pathlib import Path\nDATA = Path(__file__).parent / 'cards.json'\n",
    ],
    ids=["cycle", "unresolved", "own location"],
)
def test_does_not_move_a_module_with_a_hazard(repo, source):
    result = plan(repo.write({**MISPLACED, "app/pay/card.py": source}).session())
    assert result.moves == []
    assert (
        "Review the scope or fixed inputs of app/pay/card.py before moving to app/report/card.py"
        in messages(result)
    )


def test_does_not_hide_a_standard_module(repo):
    repo.write(
        {
            "src/tools/types.py": "",
            "src/tools/__init__.py": "",
            "src/a.py": "from tools import types\n",
            "src/b/__init__.py": "",
            "src/b/c.py": "from tools import types\n",
        }
    )
    result = plan(repo.session(source_roots=["src"]))
    assert result.moves == []
    assert messages(result) == ["Occupied destination src/types.py for src/tools/types.py"]
