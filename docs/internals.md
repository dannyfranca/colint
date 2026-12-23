# Implementation and limits

Oxc parses JS, JSX, TS and TSX, including module variants. The resolver uses TypeScript paths, configured aliases, extension substitution and workspace package exports. The checker reads static imports, exports, type queries, literal dynamic imports, simple string concatenation, `require`, `require.resolve` and `import.meta.resolve`. It does not execute bundler plugins. A shadowed `require` can produce a finding. Use source exports or map build-only entry points explicitly. Package conditions can differ from a custom runtime.

The CLI scans tracked and nonignored files in a Git root. Outside Git it walks the directory. It skips dependency, cache and common output directories. The parse cache uses file identity, size and timestamps. Colint only reuses a disk cache written by the same Colint version and rebuilds a cache from another version or an older, unversioned format. Use `--fresh` to bypass the cache manually.

## Node API

The Node API exports `check(root, config)`, `plan(root, config)` and `Session`. Use `session.update(paths)` for edits to existing source files. Create a new session for inventory, manifest or resolver changes.

## Benchmark

Run `npm run bench -- ../my-project ./policy.json` after the build. This measures fresh and cached CLI runs, same-content incremental checks and visitor replay. It also generates a temporary 12,000-file project. Visitor replay excludes the editor, IPC and Oxlint parsing. Measure the actual Oxlint command separately.

## Design references

[Shopify's Packwerk retrospective](https://shopify.engineering/a-packwerk-retrospective) describes declared dependencies and the cost of unresolved exceptions. [Nx](https://nx.dev/docs/features/enforce-module-boundaries) uses project tags for allowed dependencies. [Bazel](https://bazel.build/concepts/visibility) supports visibility by package and subtree. [JS Boundaries](https://www.jsboundaries.dev/docs/overview/) classifies files and relationships. Colint uses its own ownership analysis because the destination depends on all consumers and can change after a move. [Oxlint JavaScript plugins](https://oxc.rs/docs/guide/usage/linter/js-plugins.html) supply the per-import integration.
