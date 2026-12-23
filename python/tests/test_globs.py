import pytest

from colint_py.globs import matches


@pytest.mark.parametrize(
    ("path", "pattern", "expected"),
    [
        ("a/b.py", "a/*.py", True),
        ("a/b/c.py", "a/*.py", False),
        ("a/b/c.py", "a/**/*.py", True),
        ("a/c.py", "a/**/*.py", True),
        ("tests", "tests/**", True),
        ("tests/a/b.py", "tests/**", True),
        ("mytests/a.py", "tests/**", False),
        ("x/tests/a.py", "**/tests/**", True),
        ("setup.py", "{setup,noxfile}.py", True),
        ("a/b.py", "{a,{c,d}}/b.py", True),
        ("d/b.py", "{a,{c,d}}/b.py", True),
        ("a1.py", "a[0-9].py", True),
        ("ax.py", "a[!0-9].py", True),
        ("a.py", "./a.py", True),
        ("a.pyc", "a.py", False),
    ],
)
def test_pattern(path, pattern, expected):
    assert matches(path, [pattern]) is expected


def test_open_brace_is_an_error():
    with pytest.raises(ValueError, match="Invalid braces"):
        matches("a", ["{a,b"])
