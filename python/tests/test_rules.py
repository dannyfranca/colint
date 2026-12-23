"""One group of tests for each rule."""

import pytest

APP = {"app/__init__.py": "", "app/__main__.py": "from app import main\n"}


class TestDirectoryVisibility:
    def test_module_of_a_different_package_is_private(self, repo):
        repo.write({"pay/__init__.py": "", "pay/card.py": "", "api/view.py": "import pay.card\n"})
        assert repo.findings("directory-visibility") == [
            ("directory-visibility", "api/view.py", "pay/card.py")
        ]

    def test_package_face_is_visible_to_a_sibling(self, repo):
        repo.write({"pay/__init__.py": "", "api/view.py": "import pay\n"})
        assert repo.findings("directory-visibility") == []

    def test_module_and_package_have_the_same_scope(self, repo):
        repo.write({"x/pay/__init__.py": "", "x/a.py": "", "y/b.py": "import x.pay\nimport x.a\n"})
        assert [f[2] for f in repo.findings("directory-visibility")] == [
            "x/pay/__init__.py",
            "x/a.py",
        ]

    def test_ancestors_and_descendants_are_visible(self, repo):
        repo.write(
            {
                "app/a.py": "import app.x.y.deep\n",
                "app/x/y/deep.py": "import app.base\n",
                "app/base.py": "",
            }
        )
        assert repo.findings("directory-visibility") == []

    @pytest.mark.parametrize("user", ["tests/test_a.py", "scripts/run.py", "docs/conf.py"])
    def test_development_files_see_the_project(self, repo, user):
        repo.write({"pay/card.py": "", user: "import pay.card\n"})
        assert repo.findings("directory-visibility") == []

    def test_docs_package_is_production_code(self, repo):
        repo.write({"pay/card.py": "", "app/docs/a.py": "import pay.card\n"})
        assert len(repo.findings("directory-visibility")) == 1

    def test_generated_module_is_visible(self, repo):
        repo.write({"gen/api_pb2.py": "", "app/a.py": "import gen.api_pb2\n"})
        assert repo.findings("directory-visibility", generated=["gen/**"]) == []


class TestPlacement:
    def test_single_consumer_in_a_package(self, repo):
        repo.write(
            {
                **APP,
                "app/main.py": "from app.pay import card\n",
                "app/pay/__init__.py": "",
                "app/pay/card.py": "from app.money import x\n",
                "app/money.py": "x = 1\n",
            }
        )
        assert repo.findings() == [("placement", "app/money.py", "app/pay/money.py")]

    def test_two_packages_use_the_common_parent(self, repo):
        repo.write(
            {
                "app/a/x.py": "import app.b.z\n",
                "app/b/y.py": "import app.b.z\n",
                "app/b/z.py": "",
            }
        )
        assert repo.findings("placement") == [("placement", "app/b/z.py", "app/z.py")]

    def test_package_face_keeps_its_modules(self, repo):
        repo.write(
            {
                "app/main.py": "import app.pay\n",
                "app/pay/__init__.py": "from .card import x\n",
                "app/pay/card.py": "x = 1\n",
            }
        )
        assert repo.findings("placement") == []

    def test_tests_do_not_pull_production_code(self, repo):
        repo.write(
            {
                "app/pay/card.py": "import app.money\n",
                "app/ship/test_a.py": "import app.money\n",
                "app/money.py": "",
            }
        )
        assert repo.findings("placement") == [("placement", "app/money.py", "app/pay/money.py")]

    def test_string_that_names_the_module_holds_it(self, repo):
        repo.write(
            {
                "app/core/base.py": 'BACKEND = "app.core.redis:Backend"\n',
                "app/core/redis.py": "",
                "app/jobs/run.py": "import app.core.redis\n",
            }
        )
        assert repo.findings("placement") == [("placement", "app/core/redis.py", "app/redis.py")]
        repo.write({"app/jobs/run.py": "", "app/core/x.py": "import app.core.redis\n"})
        assert repo.findings("placement") == []

    def test_no_new_top_level_module(self, repo):
        repo.write({"a/x.py": "import b.z\n", "b/y.py": "import b.z\n", "b/z.py": ""})
        assert repo.findings("placement") == []
        assert repo.findings("directory-visibility") == [
            ("directory-visibility", "a/x.py", "b/z.py")
        ]

    def test_test_helper_follows_its_only_user(self, repo):
        repo.write({"tests/helper.py": "", "tests/pay/test_card.py": "from tests import helper\n"})
        assert repo.findings("placement") == [
            ("placement", "tests/helper.py", "tests/pay/helper.py")
        ]


class TestOrphan:
    def test_only_a_test_uses_the_module(self, repo):
        repo.write({"app/a.py": "", "tests/test_a.py": "import app.a\n"})
        assert repo.findings("orphan") == [("orphan", "app/a.py", None)]

    def test_files_that_python_or_a_tool_starts(self, repo):
        repo.write(
            {
                "app/__init__.py": "",
                "app/__main__.py": "",
                "app/wsgi.py": "",
                "app/run.py": 'if __name__ == "__main__":\n    pass\n',
                "tests/conftest.py": "",
                "tests/test_a.py": "",
                "setup.py": "",
            }
        )
        assert repo.findings("orphan") == []

    def test_entrypoints_setting(self, repo):
        repo.write({"app/task.py": ""})
        assert len(repo.findings("orphan")) == 1
        assert repo.findings("orphan", entrypoints=["app/task.py"]) == []


class TestCycle:
    def test_module_cycle(self, repo):
        repo.write({"a.py": "import b\n", "b.py": "def f():\n    import a\n"})
        finding = next(f for f in repo.session().check() if f.rule == "cycle")
        assert finding.cycle == ["a.py", "b.py", "a.py"]

    def test_type_checker_import_is_not_a_cycle(self, repo):
        repo.write(
            {
                "a.py": "import b\n",
                "b.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import a\n",
            }
        )
        assert repo.findings("cycle") == []
        assert repo.findings("orphan") == []

    def test_parent_package_that_python_runs_is_not_a_cycle(self, repo):
        repo.write({"a/__init__.py": "from a.b import x\n", "a/b.py": "import a.c\n", "a/c.py": ""})
        assert repo.findings("cycle") == []

    def test_exception_uncovers_the_next_cycle(self, repo):
        repo.write({"a.py": "import b\nimport c\n", "b.py": "import a\n", "c.py": "import a\n"})
        policy = {"rule": "cycle", "from": "b.py", "to": "a.py", "reason": "Plugin system."}
        assert repo.findings("cycle", "unused-exception", exceptions=[policy]) == [
            ("cycle", "a.py", "c.py")
        ]


PROJECTS = {
    "a/pyproject.toml": '[project]\nname = "a"\n',
    "a/a/__init__.py": "import b\n",
    "b/pyproject.toml": '[project]\nname = "b"\n',
    "b/b/__init__.py": "",
}


class TestProjects:
    def test_dependency_is_not_declared(self, repo):
        repo.write(PROJECTS)
        assert repo.findings("dependency") == [("dependency", "a/a/__init__.py", "b/b/__init__.py")]

    def test_test_uses_a_dependency_group(self, repo):
        manifest = '[project]\nname = "a"\n[dependency-groups]\ndev = ["b"]\n'
        repo.write({**PROJECTS, "a/pyproject.toml": manifest, "a/tests/test_a.py": "import b\n"})
        assert repo.findings("dependency") == [("dependency", "a/a/__init__.py", "b/b/__init__.py")]

    def test_project_cycle(self, repo):
        manifest = '[project]\nname = "b"\ndependencies = ["a"]\n'
        repo.write({**PROJECTS, "b/pyproject.toml": manifest})
        assert repo.findings("workspace-cycle") == [("workspace-cycle", "b/pyproject.toml", "a")]

    def test_roles(self, repo):
        repo.write(PROJECTS)
        roles = {"workspaces": {"app": ["b"], "library": ["a"]}, "applications": ["app"]}
        assert repo.findings("application-isolation", "layer", **roles) == [
            ("application-isolation", "a/a/__init__.py", "b/b/__init__.py")
        ]
        del roles["applications"]
        assert repo.findings("layer", **roles) == []
        assert len(repo.findings("layer", **roles, boundaries={"library": ["library"]})) == 1


def test_layers(repo):
    repo.write({"app/domain/a.py": "import app.web.b\n", "app/web/b.py": "import app.domain.a\n"})
    policy = {
        "layers": {"domain": ["app/domain/**"], "web": ["app/web/**"]},
        "layer_imports": {"domain": [], "web": ["domain"]},
    }
    assert repo.findings("layer", **policy) == [("layer", "app/domain/a.py", "app/web/b.py")]
    assert repo.findings("layer") == []


def test_development_import(repo):
    repo.write({"app/a.py": "import tests.helper\n", "tests/helper.py": ""})
    assert repo.findings("development-import") == [
        ("development-import", "app/a.py", "tests/helper.py")
    ]


def test_parse(repo):
    repo.write({"a.py": "x = (\n"})
    assert repo.findings("parse") == [("parse", "a.py", None)]


class TestPolicy:
    def test_unused_exception(self, repo):
        repo.write({"a.py": ""})
        entry = {"rule": "orphan", "from": "b.py", "to": "b.py", "reason": "Old."}
        assert repo.findings("unused-exception", exceptions=[entry]) == [
            ("unused-exception", "b.py", "b.py")
        ]

    def test_unused_override(self, repo):
        repo.write({"a.py": ""})
        off = {"files": ["a.py"], "rules": {"orphan": "off", "cycle": "off"}}
        assert repo.findings(overrides=[off]) == [("unused-override", "a.py", None)]
        silent = {"files": ["a.py"], "rules": {"unused-override": "off"}}
        assert repo.findings(overrides=[off, silent]) == []

    def test_override_with_a_target(self, repo):
        repo.write({"a/x.py": "import b.y\nimport c.z\n", "b/y.py": "", "c/z.py": ""})
        off = {"files": ["a/**"], "targets": ["b/**"], "rules": {"directory-visibility": "off"}}
        assert repo.findings("directory-visibility", overrides=[off]) == [
            ("directory-visibility", "a/x.py", "c/z.py")
        ]

    def test_ids_are_stable_and_unique(self, repo):
        repo.write({"a/x.py": "import b.y\nimport b.y\n", "b/y.py": ""})
        ids = [f.id for f in repo.session().check()]
        assert len(set(ids)) == len(ids)
        repo.write({"a/x.py": "\n\nimport b.y\nimport b.y\n"})
        assert {f.id for f in repo.session().check()} == set(ids)
