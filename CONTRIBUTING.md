# Contributing

For a large change, open an issue first.

## Set up

Use Node.js 24 or later.

```sh
npm ci
npm test
```

`npm test` builds the project, checks the types and runs the tests. The build also writes `schema.json` from `src/config.ts`. Commit both files together.

## Before you open a pull request

```sh
npm run format
npm test
node dist/cli.js check
npm run check:package
```

- Add a test for each change in behavior.
- Update the related file in `docs/`.
- If you change how Colint reads paths, start the [macOS workflow](.github/workflows/macos.yml) on your branch. Pull requests run only on Linux.
- Use a [Conventional Commits](https://www.conventionalcommits.org) title, for example `fix(placement): keep the test with its subject`. The release notes use the titles of the pull requests.

## Python version

[`python/`](python/README.md) contains colint-py, the version of Colint for Python projects. It is an independent package with its own version and tests. It shares no code with the npm package. Use [uv](https://docs.astral.sh/uv/):

```sh
cd python
uv run ruff format
uv run ruff check
uv run pytest
uv run colint-py check
```

## Release

This section is for maintainers.

1. Run `npm version minor --no-git-tag-version`, or use `patch`. Merge the change through a pull request.
2. Make sure that the macOS workflow passed on `main`. The release does not wait for it.
3. Get the new `main` branch and push the tag:

   ```sh
   git switch main && git pull
   version="v$(node -p 'require("./package.json").version')"
   git tag -a "$version" -m "$version"
   git push origin "$version"
   ```

The [release workflow](.github/workflows/release.yml) runs CI, publishes to npm and creates the GitHub release. npm trusts this workflow through OpenID Connect, so the repository has no npm token.
