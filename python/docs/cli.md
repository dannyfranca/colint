# Command line

Run `colint-py --help` for the full list of options. `python -m colint_py` starts the same program.

## Commands

| Command                                            | Result                                                                                             |
| -------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| `colint-py check`                                  | Check the full repository. Save the complete result in `.colint-py/report.json`.                   |
| `colint-py check --staged`                         | Check a temporary copy of the complete Git index, with the staged configuration.                   |
| `colint-py watch`                                  | Check again after each change to a file or to the policy. Press Ctrl+C to stop.                    |
| `colint-py list --rule placement --limit 5 --json` | Read a page from the saved report. Use the returned `next` value with `--cursor`.                  |
| `colint-py explain ID`                             | Show the evidence for one finding in the saved report.                                             |
| `colint-py plan`                                   | Save the current report and a simulation in `.colint-py/plan.json`.                                |
| `colint-py plan --apply`                           | Move the files of the saved plan and change the imports. Then check again.                         |
| `colint-py plan --apply --dry-run`                 | Show the moves and the changes to the imports. Change no source file.                              |
| `colint-py report`                                 | Also create a self-contained `.colint-py/report.html`. Open it in a browser. It needs no internet. |

A command without a name is `check`.

## Project and policy

Without `--root`, colint-py checks the working directory. Without `--config`, it uses the first of these files in the root:

1. `colint-py.toml`
2. `.colint-py.toml`
3. The `[tool.colint-py]` table of `pyproject.toml`

If none has a policy, colint-py uses the defaults. The CLI resolves explicit paths from the working directory.

```sh
colint-py report --root ../my-project --config ./policy.toml --out .colint-py/my-project
```

In the root of a Git repository, colint-py reads the tracked files and the new files that Git does not ignore. In any other folder, it reads all files. It always skips virtual environments and caches, such as `.venv` and `__pycache__`.

## Exit status and reports

Checks return 0 for success, 1 for findings, and 2 for execution errors. `plan` and `report` use the current findings for their exit status. `list`, `explain` and `--dry-run` return 0 on success.

Select a report directory with `--out`. Use separate directories to retain multiple runs. Each run writes a new `generation` value in `report.json`. A plan applies to the report only when both files have the same value. Reports contain project paths and dependency data.

colint-py keeps a cache of the files that it parsed in the report directory. Use `--fresh` to parse all files again.

## Output for agents

For agents, start with `check --json`. Output defaults to ten findings and a budget of about 8 KB. Use `--limit 0` to get only the summary and the counts. Use `--workspace services/api`, `--path src/cart` or `--rule placement` to narrow the results. Filters do not change the exit status.

IDs include the rule, file, target, proposed path and occurrence number. Line changes alone do not change an ID. Use `explain ID --all` for large records. Reserve `--all` for explicit full output.

## Git hooks and CI

Use `colint-py check --staged` in the pre-commit hook and `colint-py check --fresh` in CI. Run both at the root of the repository. Do not pass a list of changed files. A removed import can change the correct place of a file that did not change.

For [pre-commit](https://pre-commit.com), use a local hook:

```yaml
repos:
  - repo: local
    hooks:
      - id: colint-py
        name: colint-py
        entry: uv run colint-py check --staged
        language: system
        pass_filenames: false
        always_run: true
```

The staged check requires Git and temporary disk space. It checks the tree that a commit records, so it does not include files that you added with `git add --intent-to-add`. It stops if the index has merge conflicts. It does not include submodules. A policy outside the repository uses its current contents on the disk.
