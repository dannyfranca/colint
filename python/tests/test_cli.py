import json

import pytest

from colint_py.cli import run
from colint_py.output import PAGE


@pytest.fixture
def cli(repo, capsys):
    def call(*args: str) -> tuple[int, str]:
        code = run([*args, "--root", str(repo.root)])
        captured = capsys.readouterr()
        return code, captured.out + captured.err

    return call


def saved(repo, name="report.json"):
    return json.loads((repo.root / ".colint-py" / name).read_text())


def test_check_prints_and_saves_the_findings(misplaced, cli):
    code, out = cli("check")
    lines = out.splitlines()
    assert code == 1
    assert lines[:2] == [
        "2 errors in 6 files scanned. 2 match.",
        "placement 1 | directory-visibility 1",
    ]
    assert lines[2].endswith(" placement app/pay/card.py:1")
    assert "Suggested location app/report/card.py" in lines
    assert "Consumers app/report/view.py" in lines
    assert lines[-1] == f"Report {misplaced.root}/.colint-py/report.json"
    assert len(saved(misplaced)["findings"]) == 2


def test_check_passes_a_clean_project(repo, cli):
    repo.write({"app/__main__.py": ""})
    assert cli()[0] == 0


def test_list_filters_and_pages_the_saved_report(misplaced, cli):
    cli("check")
    code, out = cli("list", "--json", "--limit", "1")
    first = json.loads(out)
    assert (code, first["matching"], len(first["findings"]), first["next"]) == (0, 2, 1, 1)
    last = json.loads(cli("list", "--json", "--limit", "1", "--cursor", "1")[1])
    assert last["next"] is None
    assert last["findings"][0]["id"] != first["findings"][0]["id"]
    for option in (
        ("--rule", "placement"),
        ("--path", "app/pay/"),
        ("--path", str(misplaced.root / "app/pay")),
    ):
        found = json.loads(cli("list", "--json", *option)[1])["findings"]
        assert [f["rule"] for f in found] == ["placement"]
    assert json.loads(cli("list", "--json", "--workspace", "lib")[1])["findings"] == []


def test_explain_shows_one_finding(misplaced, cli):
    cli("check")
    finding = saved(misplaced)["findings"][0]
    code, out = cli("explain", "--json", finding["id"])
    assert code == 0
    assert json.loads(out)["findings"] == [finding]
    assert cli("explain", "gone") == (
        2,
        "colint-py failed. Unknown finding. Run colint-py list to see current IDs.\n",
    )


def test_keeps_a_page_inside_the_budget(repo, cli):
    names = [f"module_{'x' * 80}_{i}" for i in range(200)]
    repo.write({f"{n}.py": "" for n in names})
    out = cli("check", "--limit", "200")[1]
    assert len(out.encode()) <= PAGE
    assert "Next cursor" in out
    assert len(cli("check", "--all")[1].encode()) > PAGE


def test_cuts_one_large_finding(repo, cli):
    users = {f"app/{'x' * 80}_{i}/a.py": "from lib.sub import card\n" for i in range(120)}
    repo.write({**users, "lib/sub/card.py": "", "lib/keep.py": "", "main.py": ""})
    out = cli("check", "--rule", "placement")[1]
    assert "Large finding. Use explain" in out


def test_plan_saves_the_plan_of_the_report(misplaced, cli):
    code, out = cli("plan")
    assert code == 1
    assert "moves 1\nupdates 1\nremaining 0\nstable true\nrisks 0\n" in out
    proposal = saved(misplaced, "plan.json")
    assert proposal["moves"] == [{"from": "app/pay/card.py", "to": "app/report/card.py"}]
    assert proposal["generation"] == saved(misplaced)["generation"]


def test_apply_moves_the_files_of_the_saved_plan(misplaced, cli):
    cli("plan")
    code, out = cli("plan", "--apply")
    assert code == 0
    assert out.splitlines()[:2] == [
        "Move app/pay/card.py → app/report/card.py",
        "Edit app/report/view.py:1 app.pay → app.report",
    ]
    assert "moves 1\nskipped 0\nedits 1\nreviews 0\nchanged 0\n" in out
    assert (misplaced.root / "app/report/card.py").exists()
    assert not (misplaced.root / "app/pay/card.py").exists()
    assert saved(misplaced, "apply.json")["changed"] == []
    assert saved(misplaced)["findings"] == []


def test_a_dry_run_changes_no_file(misplaced, cli):
    cli("plan")
    before = {p: p.read_bytes() for p in misplaced.root.rglob("*") if p.is_file()}
    code, out = cli("plan", "--apply", "--dry-run")
    assert code == 0
    assert out.endswith("Dry run. colint-py changed no file.\n")
    data = json.loads(cli("plan", "--apply", "--dry-run", "--json")[1])
    assert (data["moves"], data["edits"], len(data["changes"]["edits"])) == (1, 1, 1)
    assert {p: p.read_bytes() for p in misplaced.root.rglob("*") if p.is_file()} == before


def test_apply_refuses_an_old_plan(misplaced, cli):
    message = "colint-py failed. Cannot read report.json. Run colint-py plan first.\n"
    assert cli("plan", "--apply") == (2, message)
    cli("plan")
    cli("check")
    assert "older than the report" in cli("plan", "--apply")[1]
    cli("plan")
    misplaced.write({"app/report/card.py": ""})
    assert "changed after the plan" in cli("plan", "--apply")[1]
    assert (misplaced.root / "app/pay/card.py").exists()


def test_report_writes_one_page(repo, cli):
    repo.write({"app/a.py": "", "app/b.py": "import app.gone  # </script>\nimport app.a\n"})
    cli("report")
    page = (repo.root / ".colint-py" / "report.html").read_text()
    assert page.startswith("<!doctype html>")
    assert "__DATA__" not in page
    assert page.count("</script>") == 2


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["deploy"], "Unknown command deploy."),
        (["check", "extra"], "Unexpected argument extra."),
        (["explain"], "Explain needs the ID of a finding."),
        (["plan", "--staged"], "--staged works only with check."),
        (["check", "--apply"], "--apply works only with plan."),
        (["plan", "--dry-run"], "--dry-run works only with plan --apply."),
        (["list", "--limit", "-1"], "Argument --limit: expected"),
        (["list", "--lim", "1"], "Unrecognized arguments"),
        (["list"], "Cannot read report.json. Run colint-py check first."),
    ],
)
def test_explains_a_wrong_command(repo, cli, args, message):
    code, out = cli(*args)
    assert code == 2
    assert out.startswith("colint-py failed. " + message)


def test_fails_for_a_wrong_policy(repo, cli):
    repo.write({"colint-py.toml": "rulez = 1\n"})
    code, out = cli()
    assert code == 2
    assert "Unknown setting rulez" in out


def test_uses_the_cache_until_a_file_changes(misplaced, cli, monkeypatch):
    cli("check")
    parsed = []
    real = __import__("colint_py.session", fromlist=["parse"]).parse

    def spy(source, package):
        parsed.append(source)
        return real(source, package)

    monkeypatch.setattr("colint_py.session.parse", spy)
    assert cli("check")[1].startswith("2 errors")
    assert parsed == []
    misplaced.write({"app/report/view.py": "import app.pay  # changed\n"})
    cli("check")
    assert parsed == [b"import app.pay  # changed\n"]
    cli("check", "--fresh")
    assert len(parsed) == 7


@pytest.mark.parametrize("content", ["", "[]", '{"format": 0}', '{"root": 1, "format": 1}'])
def test_ignores_a_damaged_cache(misplaced, cli, content):
    misplaced.write({".colint-py/cache.json": content})
    assert cli("check")[1].startswith("2 errors")


def test_leaves_no_temporary_file(misplaced, cli):
    cli("report")
    assert sorted(p.name for p in (misplaced.root / ".colint-py").iterdir()) == [
        "cache.json",
        "plan.json",
        "report.html",
        "report.json",
    ]
