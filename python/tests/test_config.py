import pytest

from colint_py.config import ConfigError, load_config, parse_config, rule_for, settings_for


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"rule": {}}, "Unknown setting rule"),
        ({"rules": {"public-api": "off"}}, "Unknown rule rules.public-api"),
        ({"rules": {"orphan": "warn"}}, 'rules.orphan must be "off" or "error"'),
        ({"ignore": "a"}, "ignore must be a list of strings"),
        ({"ignore": ["{a"]}, "Invalid braces"),
        ({"applications": ["app"]}, "Unknown application role app"),
        ({"layers": {"a": ["a/**"]}, "layer-imports": {"a": ["b"]}}, "Unknown group b"),
        ({"overrides": [{"rules": {}}]}, r"overrides\[0\].files"),
        (
            {"overrides": [{"files": ["a"], "targets": ["b"], "tests": ["c"]}]},
            "Override a with targets can change only rules",
        ),
        (
            {"exceptions": [{"rule": "parse", "from": "a", "to": "b", "reason": "c"}]},
            "Invalid exception parse",
        ),
        ({"exceptions": [{"rule": "cycle", "from": "a", "to": "b"}]}, r"exceptions\[0\].reason"),
    ],
)
def test_invalid_policy(data, message):
    with pytest.raises(ConfigError, match=message):
        parse_config(data)


def test_policy_comes_from_pyproject(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.colint-py]\nignore = ["a/**"]\n')
    assert load_config(str(tmp_path)).ignore == ["a/**"]


def test_standalone_file_wins(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.colint-py]\nignore = ["a/**"]\n')
    (tmp_path / "colint-py.toml").write_text('ignore = ["b/**"]\n')
    assert load_config(str(tmp_path)).ignore == ["b/**"]


def test_error_names_the_file(tmp_path):
    (tmp_path / "colint-py.toml").write_text("ignore = [\n")
    with pytest.raises(ConfigError, match=r"Cannot load policy .*colint-py\.toml"):
        load_config(str(tmp_path))


def test_no_policy_uses_the_defaults(tmp_path):
    assert load_config(str(tmp_path)) == parse_config({})


def test_last_matching_override_decides():
    cfg = parse_config(
        {
            "rules": {"orphan": "off"},
            "overrides": [
                {"files": ["a/**"], "rules": {"orphan": "error"}},
                {"files": ["a/b/**"], "rules": {"orphan": "off"}},
            ],
        }
    )
    assert rule_for("orphan", "c.py", cfg) == ("off", None)
    assert rule_for("orphan", "a/c.py", cfg) == ("error", 0)
    assert rule_for("orphan", "a/b/c.py", cfg) == ("off", 1)


def test_override_adds_to_a_list():
    cfg = parse_config(
        {"entrypoints": ["a.py"], "overrides": [{"files": ["b/**"], "entrypoints": ["b/c.py"]}]}
    )
    assert settings_for("b/c.py", cfg).entrypoints == ["a.py", "b/c.py"]
    assert settings_for("a.py", cfg).entrypoints == ["a.py"]
