# Colint

Colint checks module boundaries in JavaScript and TypeScript. Use the Oxlint plugin for feedback on an import. Use the CLI for the full project, including the consumers of each file. Both use the same policy. All findings are errors.

## Start

Use Node.js 24 or later on Linux. Run these commands from this checkout.

```sh
npm ci
npm test
node dist/cli.js check
node dist/cli.js report --root ../my-project --config ./policy.json --out .colint/my-project
```

The last command requires a project and a policy file. Omit `--config` to load `colint.config.ts`, then `colint.config.json`, from the project root. If neither exists, Colint uses the defaults. The CLI resolves explicit paths from the working directory. Use a trusted TypeScript configuration. Node executes it.

To use the private package in a different repository, run `npm pack` here after the build. Install the local archive as a development dependency there. Add `.colint/` to the project's Git ignore file. Use the installed binary. The package name is `@local/colint`.

## Run the checks

| Command                                         | Result                                                                                                                                                                                                                                                                          |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `colint check`                                  | Check the full project. Save the complete result in `.colint/report.json`.                                                                                                                                                                                                      |
| `colint check --staged`                         | Check a temporary copy of the complete Git index. Use installed dependencies and the staged project configuration.                                                                                                                                                              |
| `colint watch`                                  | Parse changed files again. Recheck the graph. Rebuild the session after additions, deletions or policy changes. The report directory must be outside the project. Watch does not see changes to the Git index only (`git add -f`, `git rm --cached`). Restart watch after them. |
| `colint list --rule placement --limit 5 --json` | Read a page from the saved report. Use the returned `next` value with `--cursor`.                                                                                                                                                                                               |
| `colint explain ID`                             | Show the evidence for one finding in the saved report.                                                                                                                                                                                                                          |
| `colint plan`                                   | Save the current report and a simulation in `.colint/plan.json`.                                                                                                                                                                                                                |
| `colint report`                                 | Also create a self-contained `.colint/report.html`. Open it locally.                                                                                                                                                                                                            |

Checks return 0 for success, 1 for findings, and 2 for execution errors. The simulation uses the current findings for its exit status. List and explain return 0 on a successful read. Select a report directory with `--out`. Use separate directories to retain multiple runs. Only plan and report update the simulation. Each run writes a new `generation` value in `report.json` and `plan.json`. The plan applies to the report only when the two values are equal. Reports contain project paths and dependency data.

For agents, start with `check --json`. Output defaults to ten findings and a budget of about 8 KB. Use `--limit 0` to get only the summary and the counts. The exit status does not change. Use `list --workspace apps/shop`, `--path src/cart` or `--rule` to narrow the results. Filters do not change the check status. IDs include the rule, file, target, proposed path and occurrence number. Line changes alone do not change an ID. Use `explain ID --all` for large records. Reserve `--all` for explicit full output.

Use `colint check --staged` in the pre-commit hook and `colint check --fresh` in CI. Run both at the repository root. Do not pass a list of changed files. A removed import can change ownership in an unchanged file. The staged check requires Git, temporary disk space and installed dependencies. It checks the tree that a commit records, so it excludes intent-to-add files. It includes files outside a sparse checkout. It rejects unresolved merges. Colint does not check source symlinks; it checks the file that a symlink points to. It does not include submodules. A policy outside the repository uses its current disk contents. After a cancelled check, the next staged check removes the old temporary copy.

## Configure Oxlint

Merge these fields into the root Oxlint configuration after you install the archive.

```json
{
  "jsPlugins": [{ "name": "colint", "specifier": "@local/colint/oxlint" }],
  "rules": { "colint/boundaries": "error" }
}
```

Run Oxlint from the project root. If the plugin cannot load the policy, it reports one `[policy]` error and skips the checks. To select a file, use `["error", {"config":"policy.json"}]`. The plugin resolves its optional `root` from the Oxlint working directory and `config` from that root. It checks application isolation, layers, public APIs, declared dependencies, directory visibility and unresolved imports. It caches project metadata for up to five seconds per process. Use the CLI to enforce every rule. An Oxlint suppression cannot suppress a CLI finding.

## Set a policy

Use the [JSON schema](schema.json) or import `defineConfig` from `@local/colint` in a TypeScript file. This example uses project-specific names.

```json
{
  "workspaces": {
    "products": ["apps/*"],
    "modules": ["packages/*"],
    "tools": [".", "tools/*"]
  },
  "applications": ["products"],
  "boundaries": { "products": ["modules"], "modules": ["modules"] },
  "layers": {
    "view": ["apps/*/src/ui/**"],
    "domain": ["apps/*/src/domain/**"]
  },
  "layerImports": { "domain": [], "view": ["domain"] },
  "entrypoints": ["**/src/main.ts", "**/*.config.ts"],
  "routes": { "roots": ["apps/*/src/routes"], "ignorePrefix": "-" },
  "generated": ["**/routeTree.gen.ts"],
  "colocation": {
    "sharedDirectories": ["shared"],
    "ancestorImports": "shared-only",
    "descendantImports": "allow"
  },
  "overrides": [
    { "files": ["apps/shop/**"], "aliases": { "@": "apps/shop/src" } }
  ]
}
```

Paths use forward slashes and root-relative picomatch patterns. Each package manifest starts a workspace. The nearest manifest owns a file. Without a custom map, `apps/*` has the role `applications` and `packages/*` has the role `libraries`. The default terminal role is `applications`. Set `applications` when you rename it. Role and layer names are independent. Overlapping roles or overlapping layers are configuration errors.

- **application-isolation** blocks all other workspaces from importing an application, including libraries, scripts and tests. A public export does not override this rule.
- **layer** checks the allowed destination roles in `boundaries` for cross-workspace imports. It also checks `layerImports` between distinct file layers. Unclassified endpoints and omitted source policies have no allowlist constraint.
- **public-api** requires a package export across workspaces. A relative path or an alias into another workspace fails this check. A self-reference still has to pass local visibility. **broad-export** reports the unrestricted `./*` key.
- **dependency** requires a declaration of each imported workspace. Production can use dependencies, peer dependencies or optional dependencies. Tests and development files can also use development dependencies.
- **directory-visibility** permits files in the same directory and any descendant. For example, `orders/index.ts` can compose `orders/pay/card.ts`. That card can use `orders/shared/money.ts` and `orders/pay/fields.ts`. It cannot use `orders/refunds/form.ts`, `orders/index.ts` or `orders/refunds/shared/tax.ts`. A shared branch serves its parent's subtree. The same rules apply inside that branch. Set `ancestorImports` to `allow` to permit ordinary ancestor files.
- **placement** proposes a location beside consumers in one directory or in the shared directory of their nearest common ancestor. **unnecessary-sharing** narrows a shared scope when one branch uses the file. Parent composition alone does not force a child file to move.
- **routes** describes file-based route trees, such as TanStack Router. Each pattern in `roots` selects a route folder. If two route folders are nested, the outer folder is the root. The router reads each file in a root as a route, except a file with a path segment that starts with `ignorePrefix`. The default prefix is `-`. Colint makes each route file an entry point. Files under a prefixed path are ordinary modules. Placement never proposes a route path. It puts the file in a prefixed folder beside its consumers. The folder keeps the first prefixed folder of the file, else the name of its current folder, else the file name. For example, `src/billing/card.tsx` goes to `routes/_authed/-billing/card.tsx`. In a route tree, the prefixed form of a shared directory name, such as `-shared`, is also a shared directory. Outside a route tree, `-shared` is an ordinary folder. An override can replace `roots` or `ignorePrefix`. Do not include route files in `entrypoints`, because that also pins the prefixed modules.
- **orphan** reports a production file with no direct production consumer. This is a review signal for entry points and unused files. A disconnected cycle can have consumers. Pin framework entry points in `entrypoints`. Exact manifest exports, main files, binaries and declaration files have fixed locations.
- **cycle** and **workspace-cycle** show paths that close a cycle, including type edges. Workspace checks also include manifest dependencies. The report gives witnesses and does not enumerate every possible cycle.
- **re-export** follows explicit named forwards inside a workspace and checks the original consumer. Namespace access, star expansion and arbitrary wrappers have no symbol tracing. Direct imports are still checked.
- **parse** reports syntax errors. **unresolved** reports unknown local targets and computed imports that cannot be reduced to strings. Unknown bare package names are external unless recognized as aliases. Use `external` only for trusted specifiers that need no checks.

The default test patterns include test and spec suffixes and test, tests, **tests** and e2e directories. Tests and development files do not control production placement. Test helpers can use test consumers. The default development paths include scripts directories and configuration files. The `tests` and `development` lists replace their defaults. Use `generated` to skip analysis of generated sources. A generator chooses the location of a generated file, so an import into it needs no directory visibility. Use `ignore` to remove paths from discovery. Overrides apply in order. Lists of entry points, generated paths, tests and development files accumulate. Rule and alias keys merge.

An override can have a `name`, for example the ticket that deletes it. An override with `targets` applies its `rules` only to the findings whose target matches one of the globs. The target is the imported module or, when the import does not resolve, the specifier. A finding with no target, for example `orphan` or `placement`, uses its file. Two owners can split the findings of one file by target:

```json
{
  "overrides": [
    {
      "name": "#12 move the text modules to shared",
      "files": ["apps/shop/**"],
      "targets": ["apps/shop/src/i18n/**"],
      "rules": { "directory-visibility": "off" }
    }
  ]
}
```

An override with `targets` can change only `rules`.

Set a rule to `"off"` or `"error"` under `rules`. Prefer a narrow exception with a reason. Match the source and resolved target, or the import specifier for direct imports. For a file-only finding, use the file as both paths.

```json
{
  "exceptions": [
    {
      "rule": "directory-visibility",
      "from": "apps/shop/src/pay/card.ts",
      "to": "apps/shop/src/registry.ts",
      "reason": "The framework loads one registry at this path."
    }
  ]
}
```

An exception covers one rule. **unused-exception** fails the check when an exception has no match.

**unused-override** fails the check when an override turns off a rule and that rule has no finding in the files of the override. For an override with `targets`, the finding must also match a target. Colint reports each override and rule pair once. The message gives the position of the override in `overrides`, its name, its file patterns and the rule. The finding has the same data in its `override` field. Its file is the first pattern of the override, so `--path` finds it with the findings of that area. When two or more overrides turn off the same rule for a finding, the last override hides the finding. Thus you can remove all the reported pairs together. An override that turns on a rule is not reported. Use this rule when you adopt Colint in steps: turn on all the rules, add one override for each area that is not clean, and remove the override when you fix the area. Then Colint tells you when an area is clean and its override stays in the policy.

Parse errors, unused exceptions and unused overrides cannot have exceptions.

## Interpret the simulation

The planner keeps import relationships fixed and recalculates ownership after each round. It skips known collisions, fixed destinations, changes of workspace or test scope, and files with certain unresolved graph risks. It stops when no move remains, a state repeats or 64 rounds finish. A stable plan can still have errors. Risks include proposals blocked in earlier rounds. The imports table lists sites to review. It does not rewrite specifiers, execute a build, check reflection or prove that a move is safe. Review large shared directories for missing feature boundaries before you move files.

## Implementation and limits

Oxc parses JS, JSX, TS and TSX, including module variants. The resolver uses TypeScript paths, configured aliases, extension substitution and workspace package exports. The checker reads static imports, exports, type queries, literal dynamic imports, simple string concatenation, `require` and `require.resolve`. It does not execute bundler plugins. A shadowed `require` can produce a finding. Use source exports or map build-only entry points explicitly. Package conditions can differ from a custom runtime.

The CLI scans tracked and nonignored files in a Git root. Outside Git it walks the directory. It skips dependency, cache and common output directories. The parse cache uses file identity, size and timestamps. Use `--fresh` to bypass it. The Node API exports `check(root, config)`, `plan(root, config)` and `Session`. Use `session.update(paths)` for edits to existing source files. Create a new session for inventory, manifest or resolver changes.

Run `npm run bench -- ../my-project ./policy.json` after the build. This measures fresh and cached CLI runs, same-content incremental checks and visitor replay. It also generates a temporary 12,000-file project. Visitor replay excludes the editor, IPC and Oxlint parsing. Measure the actual Oxlint command separately.

## Design references

[Shopify's Packwerk retrospective](https://shopify.engineering/a-packwerk-retrospective) describes declared dependencies and the cost of unresolved exceptions. [Nx](https://nx.dev/docs/features/enforce-module-boundaries) uses project tags for allowed dependencies. [Bazel](https://bazel.build/concepts/visibility) supports visibility by package and subtree. [JS Boundaries](https://www.jsboundaries.dev/docs/overview/) classifies files and relationships. Colint uses its own ownership analysis because the destination depends on all consumers and can change after a move. [Oxlint JavaScript plugins](https://oxc.rs/docs/guide/usage/linter/js-plugins.html) supply the per-import integration.
