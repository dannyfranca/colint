import { test } from "node:test";
import assert from "node:assert/strict";
import { project } from "./fixture.ts";
import { check, plan } from "./index.ts";

const policy = { routes: { roots: ["app/src/routes"] } };
const pairs = (r: ReturnType<typeof check>, ...rules: string[]) =>
  r.findings
    .filter((f) => rules.includes(f.rule))
    .map((f) => [f.file, f.destination ?? f.target]);

test("route files are entry points and files under a prefixed path are not", (t) => {
  const root = project(t, {
    "app/src/routes/__root.tsx": "",
    "app/src/routes/_authed.tsx": "",
    "app/src/routes/_authed/billing.tsx": 'import "./-billing/card.tsx"',
    "app/src/routes/_authed/-billing/card.tsx": "",
    "app/src/routes/_authed/-billing/unused.tsx": "",
    "app/src/routes/-draft.tsx": "",
    "app/src/routes/api/search[.]json.ts": "",
  });
  assert.deepEqual(pairs(check(root, policy), "orphan"), [
    ["app/src/routes/_authed/-billing/unused.tsx", undefined],
    ["app/src/routes/-draft.tsx", undefined],
  ]);
});

test("placement proposes a prefixed folder and never a route path", (t) => {
  const root = project(t, {
    "app/src/routes/__root.tsx": 'import "../shell/top-bar.tsx"',
    "app/src/routes/_authed/billing.tsx":
      'import "../../billing/card.tsx";import "../../billing/forms/limit.tsx";import "./-billing/fields/amount.tsx";import "../../shared/total.ts";import "../../format.ts"',
    "app/src/routes/_authed/-billing/fields/amount.tsx": "",
    "app/src/shell/top-bar.tsx": "",
    "app/src/billing/card.tsx": "",
    "app/src/billing/forms/limit.tsx": "",
    "app/src/shared/total.ts": "",
    "app/src/format.ts": "",
    "app/package.json": "{}",
  });
  const moves = pairs(check(root, policy), "placement", "unnecessary-sharing");
  assert.deepEqual(moves, [
    ["app/src/billing/card.tsx", "app/src/routes/_authed/-billing/card.tsx"],
    [
      "app/src/billing/forms/limit.tsx",
      "app/src/routes/_authed/-forms/limit.tsx",
    ],
    ["app/src/format.ts", "app/src/routes/_authed/-src/format.ts"],
    ["app/src/shared/total.ts", "app/src/routes/_authed/-total/total.ts"],
    ["app/src/shell/top-bar.tsx", "app/src/routes/-shell/top-bar.tsx"],
  ]);
});

test("a prefixed shared folder in a route tree serves sibling routes", (t) => {
  const root = project(t, {
    "app/src/routes/a/index.tsx":
      'import "../-shared/head.ts";import "../../lib/meta.ts"',
    "app/src/routes/b/index.tsx":
      'import "../-shared/head.ts";import "../../lib/meta.ts"',
    "app/src/routes/-shared/head.ts": "",
    "app/src/lib/meta.ts": "",
    "app/src/a/view.ts": 'import "../-shared/size.ts"',
    "app/src/b/view.ts": 'import "../-shared/size.ts"',
    "app/src/-shared/size.ts": "",
  });
  const r = check(root, { ...policy, entrypoints: ["app/src/{a,b}/view.ts"] });
  assert.deepEqual(pairs(r, "directory-visibility", "placement"), [
    ["app/src/-shared/size.ts", "app/src/shared/size.ts"],
    ["app/src/a/view.ts", "app/src/-shared/size.ts"],
    ["app/src/b/view.ts", "app/src/-shared/size.ts"],
    ["app/src/lib/meta.ts", "app/src/routes/-shared/meta.ts"],
    ["app/src/routes/a/index.tsx", "app/src/lib/meta.ts"],
    ["app/src/routes/b/index.tsx", "app/src/lib/meta.ts"],
  ]);
});

test("a prefixed shared folder that one route uses moves beside that route", (t) => {
  const root = project(t, {
    "app/src/routes/_authed/a.tsx": 'import "../-shared/head.ts"',
    "app/src/routes/-shared/head.ts": "",
  });
  assert.deepEqual(pairs(check(root, policy), "unnecessary-sharing"), [
    ["app/src/routes/-shared/head.ts", "app/src/routes/_authed/-head/head.ts"],
  ]);
});

test("an override sets the ignore prefix of one route tree", (t) => {
  const root = project(t, {
    "site/src/routes/index.tsx":
      'import "../lib/meta.ts";import "./~seo/tags.ts"',
    "site/src/routes/~seo/tags.ts": "",
    "site/src/routes/-old.tsx": "",
    "site/src/lib/meta.ts": "",
  });
  const r = check(root, {
    routes: { roots: ["*/src/routes"] },
    overrides: [{ files: ["site/**"], routes: { ignorePrefix: "~" } }],
  });
  assert.deepEqual(pairs(r, "orphan", "placement"), [
    ["site/src/lib/meta.ts", "site/src/routes/~lib/meta.ts"],
  ]);
  assert.throws(
    () => check(root, { routes: { roots: ["*"], ignorePrefix: "a/" } }),
    /ignore prefix/,
  );
});
