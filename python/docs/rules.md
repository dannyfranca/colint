# Rules

All findings are errors. All rules are on by default, but `layer` and `application-isolation` do nothing until you configure [groups](configuration.md#roles-and-layers). Set a rule to `"off"` in the [policy](configuration.md) to disable it.

Some rules use these terms:

- A **project** is a folder with a `pyproject.toml` file, together with the files below it that no other project owns. Reports call it a workspace.
- A **development file** is a test, a script, an example or a documentation file. All other files are **production** files.
- A **consumer** of a module is a file that imports it. For a production module, only production files count.
- `pay/__init__.py` and `pay.py` are the same module `pay` to Python. Thus colint-py treats the two as files of the parent folder of `pay`.

## `directory-visibility`

A module is private to its package. Files in the same package and in the packages below it can import it. A file can also import a module in a package below its own package. Other files cannot.

For this example, look at the package `orders`:

```
orders/
  __init__.py
  money.py
  pay/
    __init__.py
    card.py
    fields.py
  refunds/
    __init__.py
    form.py
```

- `orders/pay/card.py` can import `orders/pay/fields.py`, `orders/money.py` and `orders/refunds/__init__.py`.
- `orders/pay/card.py` cannot import `orders/refunds/form.py`. This module is private to `refunds`.
- `orders/money.py` can import `orders/pay/card.py`, because `pay` is a part of `orders`.

To correct a finding, import the name from the package, or move the common code to the nearest common package. This rule does not check development files or generated files. It does not check imports between two projects.

## `placement`

A module lives in the lowest package that contains all its consumers. This rule reports a module with a different location and proposes the correct one.

- A module that only one package uses goes into that package.
- A module that two packages use goes to their nearest common parent package. There is no special folder for shared code.
- A module that its own package uses stays where it is, also when packages below it use the module.

Consumers in other projects do not count. The rule does not propose a new top-level module in a source root that holds only packages, because this changes what the project installs.

These files keep their location:

- `__init__.py`, `__main__.py`, `conftest.py`, `setup.py` and `noxfile.py`
- Files in `entrypoints`
- Targets of scripts and entry points in `pyproject.toml`

## `orphan`

This rule reports a production module that no production code uses. It also reports a development file, such as a test helper, that no file uses. This is a review signal for entry points and unused files.

An import and a string with the full name of a module, such as `"shop.orders.apps"` in a settings file, are uses. A module with an `if __name__ == "__main__":` block is a program, so it is not a finding. A module that only an unused module imports has a consumer. colint-py reports it after you remove the unused module.

Add a module that a framework or a user of your library starts to `entrypoints`.

## `cycle`

This rule shows a path of imports that closes a cycle. An import in a function counts, because the two modules still depend on each other. An import in an `if TYPE_CHECKING:` block does not count, because Python does not run it. The report gives examples and does not list every possible cycle.

## `workspace-cycle`

This rule shows projects that depend on each other in a cycle. It uses the imports and the dependencies in `pyproject.toml`.

## `dependency`

If a file imports a module of a different project in the repository, its own `pyproject.toml` must declare that project. Production can use `dependencies` and `optional-dependencies`. Development files can also use `dependency-groups`. The rule also reads the related tables of uv and Poetry.

This rule does not check a project whose `pyproject.toml` has no `[project]` or `[tool.poetry]` table. It does not check production files if the dependencies are `dynamic`. It does not check packages from PyPI. Use a tool such as [deptry](https://deptry.com) for them.

## `development-import`

This rule reports a production file that imports a development file. Move the code that production needs to a production module.

## `layer`

This rule checks the imports between the layers in `layers` and between the roles in `workspaces`. It does nothing without [configuration](configuration.md#roles-and-layers).

## `application-isolation`

This rule prevents all other projects from importing an application. It does nothing unless you name the roles of your applications in [`applications`](configuration.md#roles-and-layers).

## `unresolved`

This rule reports an import that finds no module, when the repository shows that the module is local. There are three cases:

- A relative import that finds no file
- An import of a name that does not exist in a local package
- An import whose name matches a Python file that is not in a source root

Correct the import, or add the folder to [`source-roots`](configuration.md#source-roots). All other unknown names are external packages. An import in a `try` block that catches `ImportError` is optional, so it is not a finding.

## `parse`

This rule reports files that Python cannot parse.

## `unused-exception`

This rule reports an exception that matches no finding.

## `unused-override`

This rule reports an override that turns off a rule when the rule has no finding in the files of the override. Use it when you adopt colint-py in steps:

1. Turn on all the rules.
2. Add one override for each area that is not clean.
3. Correct one area. colint-py tells you when you can remove its override.
