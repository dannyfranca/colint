from textwrap import dedent

from colint_py.parser import Parsed, parse


def requests(text: str, package: bool = False):
    out = parse(dedent(text).encode(), package)
    return [(r.kind, "." * r.level + r.module, [n for n, _, _ in r.names]) for r in out.requests]


def test_import_forms():
    assert requests(
        """
        import a.b, c as d
        from a import b, c
        from . import x
        from ..y import *
        """
    ) == [
        ("import", "a.b", []),
        ("import", "c", []),
        ("from", "a", ["b", "c"]),
        ("from", ".", ["x"]),
        ("from", "..y", ["*"]),
    ]


def test_calls_that_name_a_module():
    assert requests(
        """
        importlib.import_module("a.b")
        import_module(".c", __package__)
        mocker.patch("a.b.call")
        patch.dict("a.b.table", {})
        pytest.importorskip("z")
        import_module(name)
        setattr(obj, "name", 1)
        """
    ) == [
        ("call", "a.b", []),
        ("call", ".c", []),
        ("patch", "a.b.call", []),
        ("patch", "a.b.table", []),
        ("call", "z", []),
    ]


def test_type_checker_imports():
    out = parse(
        dedent(
            """
            if TYPE_CHECKING:
                import a
            else:
                import b
            if not typing.TYPE_CHECKING:
                import c
            else:
                import d
            """
        ).encode()
    )
    assert [(r.module, r.typing) for r in out.requests] == [
        ("a", True),
        ("b", False),
        ("c", False),
        ("d", True),
    ]


def test_optional_imports():
    out = parse(
        dedent(
            """
            try:
                import a
            except ImportError:
                import b
            try:
                import c
            except ValueError:
                pass
            """
        ).encode()
    )
    assert [(r.module, r.optional) for r in out.requests] == [
        ("a", True),
        ("b", True),
        ("c", False),
    ]


def test_strings_that_name_a_module():
    out = parse(b'a = "app.jobs:run"\nb = "not a module"\nc = f"app.{x}"\nd = "app.x"\n')
    assert [m[0] for m in out.mentions] == ["app.jobs:run", "app.x"]


def test_package_names():
    out = parse(
        dedent(
            """
            from .a import b as c
            import d.e
            f, (g, *h) = 1, (2, 3)
            def i(): local = 1
            class J: attribute = 1
            if x:
                with y as k: pass
            __all__ = ["card"] + ["f"]
            """
        ).encode(),
        package=True,
    )
    assert out.bound == {"c", "d", "f", "g", "h", "i", "J", "k", "__all__"}
    assert [r.module for r in out.requests if r.kind == "all"] == ["card", "f"]


def test_main_guard():
    assert parse(b'if __name__ == "__main__":\n    pass\n').script
    assert not parse(b'if name == "__main__":\n    pass\n').script


def test_column_counts_characters():
    out = parse('x = "é"; import a\n'.encode())
    assert (out.requests[0].line, out.requests[0].column) == (1, 17)


def test_syntax_error():
    issue = parse(b"a = 1\nb = (\n").issue
    assert issue is not None
    assert issue.line == 2


def test_null_byte():
    assert parse(b"a = 1\0").issue is not None


def test_cache_form_keeps_all_data():
    out = parse(b'from . import a\nimport b\nc = "d.e"\nif TYPE_CHECKING:\n    import x\n', True)
    assert Parsed.load(out.dump()) == out
