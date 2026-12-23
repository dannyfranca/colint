# colint-py

colint-py checks module boundaries and file locations in Python projects. It finds the files that import each module, and tells you where the module belongs. It is the Python version of [Colint](https://github.com/dannyfranca/colint).

- **Boundaries.** A module is private to its package and to the packages below it. Other packages import from the package itself, not from its internal modules.
- **Colocation.** A module lives in the lowest package that contains all the production code that uses it.
- **Cycles and unused files.** colint-py reports import cycles, project cycles and modules that no production code imports.
- **Automatic moves.** colint-py can simulate the moves that it proposes, make them and change the imports.

colint-py reads your code with the `ast` module of Python. It does not import or run your code. It has no dependencies.

## Install

colint-py requires Python 3.11 or later on Linux or macOS. Windows is not tested. The version of Python that runs colint-py must understand the syntax of your code.

colint-py is not on PyPI yet. Install it from the Git repository:

```sh
uv add --dev "colint-py @ git+https://github.com/dannyfranca/colint@python-colint#subdirectory=python"
```

Add `.colint-py/` to your `.gitignore` file. colint-py writes its reports there.

## Quick start

Run a check in the root of your repository. A configuration is not necessary.

```sh
uv run colint-py check
```

In this example, only `shop/orders/total.py` imports `shop/money.py`:

```
39be7ae653d82590 placement shop/money.py:1
Place the module in the lowest package that contains all its consumers.
Suggested location shop/orders/money.py
Consumers shop/orders/total.py
```

Simulate the moves, look at them, and then apply them:

```sh
uv run colint-py plan
uv run colint-py plan --apply --dry-run
uv run colint-py plan --apply
```

Commit your work before you apply a plan. Then you can use Git to examine or cancel the changes.

## Configure

Add a table to the `pyproject.toml` file in the root of your repository:

```toml
[tool.colint-py]
entrypoints = ["src/shop/worker.py"]
```

Files in `entrypoints` need no consumer and keep their location. colint-py finds the targets of `[project.scripts]` itself.

**If your project is a library**, put its public modules in `entrypoints`. Your users import these modules, but colint-py cannot see your users. Without this setting, it can report a public module as unused or propose to move it.

If your project has many findings, add one override for each area that is not clean. colint-py tells you when you can remove it. See [`unused-override`](docs/rules.md#unused-override).

## Run it in hooks and CI

| Where           | Use                                                    |
| --------------- | ------------------------------------------------------ |
| Pre-commit hook | `uv run colint-py check --staged`                      |
| CI              | `uv run colint-py check --fresh`                       |
| Terminal        | `uv run colint-py watch`                               |
| Coding agent    | `uv run colint-py check --json`, with an output budget |
| Browser         | `uv run colint-py report`, a self-contained HTML file  |

The exit status is 0 for success, 1 for findings and 2 for execution errors.

## Documentation

- [Command line](docs/cli.md): commands, reports, output for agents, hooks and CI
- [Configuration](docs/configuration.md): file groups, projects, layers, overrides and exceptions
- [Rules](docs/rules.md): what each rule reports
- [Plan and apply](docs/plan.md): how colint-py selects and makes the moves
- [Implementation and limits](docs/internals.md): how colint-py reads imports, and what it cannot see

## License

[MIT](LICENSE)
