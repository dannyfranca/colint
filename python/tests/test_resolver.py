"""How Python imports become edges between files."""


def test_src_and_flat_layouts(repo):
    repo.write(
        {
            "src/app/__init__.py": "",
            "src/app/a.py": "import app.b\nfrom app import c\nfrom .d import x\n",
            "src/app/b.py": "",
            "src/app/c.py": "",
            "src/app/d.py": "x = 1\n",
            "tool/a.py": "from tool.b import x\n",
            "tool/b.py": "x = 1\n",
        }
    )
    assert repo.edges("src/app/a.py") == ["src/app/b.py", "src/app/c.py", "src/app/d.py"]
    assert repo.edges("tool/a.py") == ["tool/b.py"]


def test_name_in_a_package_wins_over_a_module(repo):
    repo.write(
        {
            "a.py": "from kit import serve, other\n",
            "kit/__init__.py": "def serve(): ...\n",
            "kit/serve.py": "",
            "kit/other.py": "",
        }
    )
    assert repo.edges("a.py") == ["kit/__init__.py", "kit/other.py"]


def test_package_can_expose_its_module(repo):
    repo.write(
        {
            "a.py": "from pay import card\n",
            "pay/__init__.py": "from . import card\n",
            "pay/card.py": "",
            "pay/refund.py": "from pay import card\n",
        }
    )
    assert repo.edges("a.py") == ["pay/__init__.py"]
    assert repo.edges("pay/refund.py") == ["pay/card.py"]


def test_all_list_exposes_a_module(repo):
    repo.write({"pay/__init__.py": '__all__ = ["card", "VALUE"]\nVALUE = 1\n', "pay/card.py": ""})
    assert repo.edges("pay/__init__.py") == ["pay/card.py"]


def test_folder_without_init(repo):
    repo.write(
        {
            "a.py": "import ns.pkg.mod\nfrom ns.pkg import mod, missing\n",
            "ns/pkg/mod.py": "",
        }
    )
    assert repo.edges("a.py") == ["ns/pkg/mod.py", "ns/pkg/mod.py"]


def test_regular_package_hides_a_folder(repo):
    repo.write(
        {
            "pyproject.toml": '[project]\nname = "x"\n',
            "app/notes.py": "",
            "src/app/__init__.py": "",
            "src/app/core.py": "",
            "src/app/main.py": "import app.core\n",
        }
    )
    assert repo.edges("src/app/main.py") == ["src/app/core.py"]


def test_other_project(repo):
    repo.write(
        {
            "kit/pyproject.toml": '[project]\nname = "My.Kit"\n',
            "kit/src/my_kit/__init__.py": "",
            "kit/src/my_kit/seed.py": "",
            "run/pyproject.toml": '[project]\nname = "run"\ndependencies = ["my-kit>=1"]\n',
            "run/src/run/__init__.py": "",
            "run/src/run/main.py": "from my_kit.seed import seed_for\n",
        }
    )
    assert repo.edges("run/src/run/main.py") == ["kit/src/my_kit/seed.py"]
    assert repo.findings("dependency", "directory-visibility", "unresolved") == []


def test_tests_import_their_neighbors(repo):
    repo.write(
        {
            "tests/unit/test_a.py": "import helper\nimport shared\n",
            "tests/unit/helper.py": "",
            "tests/conftest.py": "",
            "tests/shared.py": "",
        }
    )
    assert repo.edges("tests/unit/test_a.py") == ["tests/unit/helper.py", "tests/shared.py"]


def test_a_script_finds_the_module_beside_it_first(repo):
    repo.write({"card.py": "", "tools/card.py": "", "tools/run.py": "import card\n"})
    assert repo.edges("tools/run.py", development=["tools/**"]) == ["tools/card.py"]


def test_external_names(repo):
    repo.write(
        {
            "pyproject.toml": '[project]\nname = "x"\ndependencies = ["requests"]\n',
            "a.py": "import json\nimport requests\nimport comfy.model\n",
            "tools/requests.py": "",
            "tools/json.py": "",
        }
    )
    assert repo.findings("unresolved") == []


def test_unresolved_names_a_local_file(repo):
    files = {"app/main.py": "import worker\n", "jobs/deep/worker.py": ""}
    repo.write(files)
    assert repo.findings("unresolved") == [("unresolved", "app/main.py", "worker")]
    assert repo.findings("unresolved", source_roots=["jobs/deep"]) == []
    assert repo.edges("app/main.py", source_roots=["jobs/*"]) == ["jobs/deep/worker.py"]


def test_unresolved_relative_import(repo):
    repo.write(
        {
            "a/__init__.py": "",
            "a/b.py": "from .missing import x\nfrom .native import y\ntry:\n"
            "    from .fast import z\nexcept ImportError:\n    z = None\n",
            "a/native.pyi": "",
        }
    )
    assert repo.findings("unresolved") == [("unresolved", "a/b.py", ".missing")]
    assert repo.findings("unresolved", external=["a.missing"]) == []


def test_generated_version_file(repo):
    repo.write(
        {
            "pyproject.toml": '[project]\nname = "a"\n[tool.hatch.build.hooks.vcs]\n'
            'version-file = "a/_version.py"\n',
            "a/__init__.py": "from ._version import version\nfrom a import _version\n",
        }
    )
    assert repo.findings("unresolved") == []


def test_strings_are_uses_but_not_imports(repo):
    repo.write(
        {
            "app/__init__.py": "",
            "app/main.py": 'SERVER = "app.web:create"\n',
            "app/web.py": "",
            "tests/test_web.py": '@patch("app.web.create")\ndef test_x(): ...\n',
        }
    )
    session = repo.session()
    assert [(u.source, u.target, u.kind) for u in session.graphs.uses] == [
        ("app/main.py", "app/web.py", "text"),
        ("tests/test_web.py", "app/web.py", "patch"),
    ]
    assert repo.findings("orphan") == [("orphan", "app/main.py", None)]


def test_project_script_is_an_entry_point(repo):
    repo.write(
        {
            "pyproject.toml": '[project]\nname = "app"\n[project.scripts]\napp = "app.cli:main"\n',
            "app/__init__.py": "",
            "app/cli.py": "",
        }
    )
    assert repo.findings() == []


def test_poetry_manifest(repo):
    repo.write(
        {
            "a/pyproject.toml": '[tool.poetry]\nname = "a"\npackages = [{include="a", from="lib"}]\n'
            '[tool.poetry.dependencies]\nb = "*"\n[tool.poetry.scripts]\na = "a.cli:main"\n',
            "a/lib/a/__init__.py": "",
            "a/lib/a/cli.py": "import b\n",
            "b/pyproject.toml": '[tool.poetry]\nname = "b"\n',
            "b/b/__init__.py": "",
        }
    )
    assert repo.findings() == []
    assert repo.edges("a/lib/a/cli.py") == ["b/b/__init__.py"]
