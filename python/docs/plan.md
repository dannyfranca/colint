# Plan and apply

`colint-py plan` simulates the moves that the placement findings propose. `colint-py plan --apply` makes them.

## Interpret the simulation

One move can change the correct location of a different module. The planner thus moves the modules in memory, calculates the findings again, and continues until no move remains. It stops after 64 rounds.

A stable plan can still have findings. The planner does not run your code and cannot prove that a move is safe. Run your tests after you apply a plan.

The planner does not propose a move in these conditions. A risk tells the reason:

- The destination is occupied by a file, a package or a module that Python finds first.
- Two modules want the same destination.
- The module is part of an import cycle, or has a `parse` or `unresolved` finding.
- The module reads its own location, for example with `__file__` or `__package__`.
- The move changes a production file into a test, or the opposite.

### Tests

A test moves with its module only if it is beside the module, or in a test folder beside the module. The subject of `test_money.py` or `money_test.py` is `money.py`. If no module has this name, the subject is the only production module that the test imports.

The `tests/` folder at the top of a project is a separate tree. Its files stay in place, and apply changes their imports.

A test also stays if the move gives it different `conftest.py` files.

## Apply the plan

1. Commit your work.
2. Run `colint-py plan` and read the plan.
3. Run `colint-py plan --apply --dry-run` and read the changes.
4. Run `colint-py plan --apply` with the same `--root`, `--config` and `--out` values.
5. Read the `Review` lines and correct these places.
6. Run your formatter and your tests. Apply does not sort imports.

Apply stops with exit status 2 and changes no file if the files or the policy changed after the plan.

Apply uses `git mv`, so `git status` shows a rename. It changes these texts in all files of the repository:

- `import` and `from` statements, also in functions and in `if TYPE_CHECKING:` blocks
- The expressions that use the full name of a module, such as `shop.money.total()` after `import shop.money`
- The names of modules in `import_module("...")`, and in the strings of `patch("...")`

An absolute import stays absolute. A relative import stays relative, unless the module goes to a different top-level package.

### Moves that apply does not make

Before apply changes a file, it checks the new imports in memory. It does not make a move if an import then reaches a different module, or if it cannot change an import safely. A `Skip` line gives the reason. These are examples:

- The import has comments between its names, and the names must go to different statements.
- The new name has a different meaning in the file.
- The code reaches the module as an attribute of its package, without an import of the module.
- The `__all__` list of a package exports the module.
- The name of the module is not one plain string.

A module and the tests that move with it are one group. If one stays, all stay.

### Places to review

A `Review` line shows a text that still names the old place, such as a path in a document, a CI file or a settings file. The Python files come first. Apply does not change these texts, and your code can fail until you correct them. For example, `"shop.money:Total"` in a settings value loads the module by its old name.

A line can also show a quoted file name, such as `ROOT / "money.py"`. Apply lists it only in the Python files of the same project, and only if one Python file of the project has this name. Apply cannot find a name that your code builds at run time.

### After the moves

Apply checks the repository again and writes `report.json` and `apply.json`. A `Changed target` line shows an import that does not reach the moved module. The exit status is 1 if there is such a line or if findings remain. Output has a budget of about 8 KB. Use `--all` for all lines, or read `apply.json`.
