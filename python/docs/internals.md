# Implementation and limits

colint-py uses only the standard library of Python. It parses files with `ast` and reads `pyproject.toml` with `tomllib`. It does not import your modules, so it does not run your code and does not need your virtual environment.

## What counts as an import

| Code                                                     | `cycle` | Other rules                                |
| -------------------------------------------------------- | ------- | ------------------------------------------ |
| `import a.b`, `from a import b`, `from . import b`       | Yes     | Yes                                        |
| An import in a function                                  | Yes     | Yes                                        |
| An import in `if TYPE_CHECKING:`                         | No      | Yes                                        |
| `import_module("a.b")`, `__import__("a.b")`              | Yes     | Yes                                        |
| `pytest.importorskip("a.b")`                             | Yes     | Yes                                        |
| A submodule in the `__all__` list of a package           | Yes     | Yes                                        |
| `patch("a.b.name")` and other strings that name a module | No      | A use for `orphan`, a limit on `placement` |
| `import_module(name)` with a name from a variable        | No      | No                                         |

If `pay/__init__.py` binds a name such as `card`, `from pay import card` outside `pay` reaches `pay/__init__.py`. Thus a package can export the names that it wants to make public.

An import of `a.b.c` also runs `a/__init__.py` and `a/b/__init__.py`. colint-py does not count these as imports.

## How it finds a module

For each import, colint-py searches these places in order:

1. For a development file, the folders that Python or pytest adds to `sys.path`: the folder of the file and the folders of its `conftest.py` files
2. The [source roots](configuration.md#source-roots) of the project
3. The source roots of the other projects in the repository, declared dependencies first

Names in the standard library are external. All names that do not match a local file are also external.

## Limits

- colint-py does not know who uses a library outside the repository. Put public modules in `entrypoints`.
- It does not know the names that a framework builds at run time, such as plugins that a folder scan loads. Put these files in `entrypoints`.
- It does not evaluate changes of `sys.path`.
- It reads `.py` files. It does not read notebooks, stub files (`.pyi`) or Cython files.
- A package that exports a name through `__init__.py` counts as the consumer of the module. colint-py does not follow the name to the final consumer.
- It has no editor plugin. Use `colint-py watch` in a terminal.

## Design references

[Import Linter](https://import-linter.readthedocs.io) and [Tach](https://github.com/gauge-sh/tach) check import rules that you write. colint-py calculates the correct location of each module from its consumers, so it needs no list of modules. The rules follow [Colint](https://github.com/dannyfranca/colint) for JavaScript and TypeScript.
