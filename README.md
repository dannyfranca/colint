# Colint

[![npm](https://img.shields.io/npm/v/@dannyfranca/colint)](https://www.npmjs.com/package/@dannyfranca/colint)
[![CI](https://github.com/dannyfranca/colint/actions/workflows/ci.yml/badge.svg)](https://github.com/dannyfranca/colint/actions/workflows/ci.yml)

Colint checks module boundaries and file locations in JavaScript and TypeScript projects. It finds the files that import each module, and tells you where the module belongs.

- **Boundaries.** Applications stay isolated. Packages use the public exports and the declared dependencies of other packages.
- **Colocation.** A file stays beside the files that use it. Shared code goes to the nearest shared directory, not to a global one.
- **Cycles and unused files.** Colint reports import cycles, workspace cycles and files that no production file imports.
- **Automatic moves.** Colint can simulate the moves that it proposes, make them with `git mv` and change the imports.

Colint has a CLI for the full project and an [Oxlint](https://oxc.rs) plugin for feedback on each import. Both use the same policy.

For Python projects, see [colint-py](python/README.md).

## Install

Colint requires Node.js 24 or later on Linux or macOS. Windows is not tested.

```sh
npm install --save-dev @dannyfranca/colint
```

Add `.colint/` to your `.gitignore` file. Colint writes its reports there.

## Quick start

Run a check in the root of your project. A configuration file is not necessary.

```sh
npx colint check
```

In this example, only `orders/total.ts` imports `format.ts`:

```
b55dffacbd10512f placement apps/shop/src/format.ts:1
Place the file in the narrowest scope required by its consumers.
Suggested location apps/shop/src/orders/format.ts
Consumers apps/shop/src/orders/total.ts
```

Simulate the moves, look at them, and then apply them:

```sh
npx colint plan
npx colint plan --apply --dry-run
npx colint plan --apply
```

## Configure

Create `colint.config.json` in the root of your project:

```json
{
  "$schema": "./node_modules/@dannyfranca/colint/schema.json",
  "entrypoints": ["**/src/main.ts"],
  "boundaries": {
    "applications": ["libraries"],
    "libraries": ["libraries"]
  }
}
```

By default, `apps/*` has the role `applications` and `packages/*` has the role `libraries`. Files in `entrypoints` need no consumer and keep their location.

You can also use `colint.config.ts`:

```ts
import { defineConfig } from "@dannyfranca/colint";

export default defineConfig({
  entrypoints: ["**/src/main.ts"],
});
```

Node.js loads this file. If the nearest `package.json` contains `"type": "commonjs"`, use the JSON file or change the type to `module`.

If your project has many findings, add one override for each area that is not clean. Colint tells you when you can remove it. See [`unused-override`](docs/rules.md#unused-override).

## Run it in hooks, CI and the editor

| Where           | Use                                               |
| --------------- | ------------------------------------------------- |
| Pre-commit hook | `npx colint check --staged`                       |
| CI              | `npx colint check --fresh`                        |
| Editor          | The [Oxlint plugin](docs/oxlint.md)               |
| Coding agent    | `npx colint check --json`, with an output budget  |
| Browser         | `npx colint report`, a self-contained HTML report |

The exit status is 0 for success, 1 for findings and 2 for execution errors.

## Documentation

- [Command line](docs/cli.md): commands, reports, output for agents, hooks and CI
- [Configuration](docs/configuration.md): workspaces, layers, routes, overrides and exceptions
- [Rules](docs/rules.md): what each rule reports
- [Plan and apply](docs/plan.md): how Colint selects and makes the moves
- [Oxlint plugin](docs/oxlint.md): setup and scope
- [Implementation and limits](docs/internals.md): parser, resolver, Node API and design references

## Status

Colint is a small personal project. It has a version below 1.0, so a minor version can contain breaking changes. [Issues](https://github.com/dannyfranca/colint/issues) and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
