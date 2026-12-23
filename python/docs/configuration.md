# Configuration

colint-py reads its policy from the `[tool.colint-py]` table of the `pyproject.toml` file in the root of the repository. You can also use a `colint-py.toml` or `.colint-py.toml` file. That file has the same keys without the `tool.colint-py` prefix. All keys are optional. An unknown key is an error.

This example uses project-specific names:

```toml
[tool.colint-py]
entrypoints = ["services/*/src/*/settings.py"]
generated = ["**/*_pb2.py"]
ignore = ["third_party/**"]
source-roots = ["services/worker/lib"]
applications = ["services"]

[tool.colint-py.workspaces]
services = ["services/*"]
libraries = ["libs/*"]

[tool.colint-py.boundaries]
services = ["libraries"]
libraries = ["libraries"]

[tool.colint-py.rules]
orphan = "off"
```

Paths use forward slashes and start at the root of the repository. A pattern can contain `*`, `**`, `?`, `[abc]` and `{a,b}`. A single `*` does not match a slash.

## File groups

| Key                | Files                                                                       | Default                                                                                     |
| ------------------ | --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `entrypoints`      | Need no consumer and keep their location                                    | None. colint-py adds the targets of scripts and entry points in `pyproject.toml`            |
| `tool-entrypoints` | Need no consumer, but can move                                              | Test files, `conftest.py`, `setup.py`, `noxfile.py`, `asgi.py`, `wsgi.py`, Sphinx `conf.py` |
| `tests`            | Tests and test helpers                                                      | `test_*.py`, `*_test.py`, `conftest.py`, `tests/` and the `test/` folder of a project       |
| `development`      | Scripts, documentation and examples                                         | `setup.py`, `noxfile.py` and the folders in the list below                                  |
| `generated`        | Files that a tool writes. colint-py does not check them, but finds them     | None. colint-py adds the version files of `hatch-vcs` and `setuptools-scm`                  |
| `ignore`           | Files that colint-py does not see                                           | None                                                                                        |
| `external`         | Names of modules, not paths. An import of a matching name is always correct | None                                                                                        |

The default development folders are `scripts/`, `docs/`, `doc/`, `docs_src/`, `examples/`, `example/` and `benchmarks/`. They count only at the top of a project, because a package with such a name can hold production code.

The `tests`, `development` and `tool-entrypoints` lists replace their defaults. To add a pattern to a default, use an [override](#overrides).

Tests and development files do not control the location of production code. They can import all modules of their own project.

### Libraries

Put the public modules of a library in `entrypoints`. If you do not, colint-py sees no consumer for a module that only your users import:

```toml
[tool.colint-py]
entrypoints = ["src/shop/client.py", "src/shop/errors.py"]
```

## Source roots

A source root is a folder that Python searches for modules. Each project has the project folder and `src/` as source roots, if they hold Python files. colint-py also reads the source roots of these tools from `pyproject.toml`: pytest (`pythonpath`), setuptools, Hatch, uv, Poetry and Maturin.

Packages without an `__init__.py` file work.

If your code changes `sys.path`, or sets `PYTHONPATH`, colint-py cannot know the result. It then reports [`unresolved`](rules.md#unresolved). Add the folders to `source-roots`.

## Projects

Each `pyproject.toml` file starts a project. The nearest `pyproject.toml` file above a file owns the file. A project keeps its modules: no placement finding crosses to a different project.

## Roles and layers

These settings have no defaults. Without them, the `layer` and `application-isolation` rules do nothing.

- `workspaces` gives a role to projects. The patterns match the folders of the projects.
- `boundaries` tells which roles a role can import. A role without an entry can import all roles.
- `applications` names the roles that no other project can import.
- `layers` gives a layer to files. The patterns match files.
- `layer-imports` tells which other layers a layer can import. A layer without an entry can import all layers.

```toml
[tool.colint-py.layers]
domain = ["src/shop/*/domain/**"]
web = ["src/shop/*/web/**"]

[tool.colint-py.layer-imports]
domain = []
web = ["domain"]
```

A file or project that matches two groups of the same table is a configuration error.

## Overrides

An override changes the policy for some files. Overrides apply in order. For a rule, the last match wins. The lists of file groups accumulate, and an override list does not remove the defaults.

```toml
[[tool.colint-py.overrides]]
files = ["services/billing/**"]
development = ["services/billing/tools/**"]

[[tool.colint-py.overrides]]
name = "#12 split the billing package"
files = ["services/billing/**"]
targets = ["services/billing/src/billing/tax/**"]
rules = { directory-visibility = "off" }
```

`name` is optional, for example the ticket that removes the override. An override with `targets` applies only to the findings whose target matches. The target is the imported module or, when colint-py cannot find it, the name in the import. For a finding without a target, such as `orphan` or `placement`, it is the file itself. An override with `targets` can change only `rules`.

## Exceptions

Set a rule to `"off"` or `"error"` in `rules` to change it for the full repository. Prefer a narrow exception with a reason:

```toml
[[tool.colint-py.exceptions]]
rule = "directory-visibility"
from = "src/shop/orders/pay/card.py"
to = "src/shop/orders/refunds/form.py"
reason = "The payment form shows the refund form until ticket 31 is done."
```

`from` matches the file of the finding. `to` matches the imported module or the name in the import. For a finding without a target, use the same file for both. The `parse`, `unused-exception` and `unused-override` rules cannot have exceptions.
