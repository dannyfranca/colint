import { test } from "node:test";
import assert from "node:assert/strict";
import { project } from "./fixture.ts";
import { check } from "./index.ts";
const workspace = {
  "apps/web/package.json": '{"name":"web","dependencies":{"kit":"*"}}',
  "apps/api/package.json": '{"name":"api","exports":{"./*":"./src/*"}}',
  "apps/api/src/run.ts": "export type A=string",
  "packages/kit/package.json": '{"name":"kit","exports":{".":"./index.ts"}}',
  "packages/kit/index.ts": 'export {value} from "./private.ts"',
  "packages/kit/private.ts": "export const value = 1",
};
test("apply the role before package exports and reject deep paths", (t) => {
  const root = project(t, {
    ...workspace,
    "apps/web/main.ts": `import type {A} from 'api/run.ts'
 import {value} from 'kit'
 import 'kit/private.ts'
 import '../../packages/kit/private.ts'
 import('api/run.ts')`,
  });
  const r = check(root, {
    entrypoints: ["apps/web/main.ts", "apps/api/src/run.ts"],
  });
  assert.deepEqual(
    r.findings.map((x) => x.rule).sort(),
    [
      "application-isolation",
      "application-isolation",
      "dependency",
      "dependency",
      "broad-export",
      "public-api",
      "public-api",
    ].sort(),
  );
});
test("type-only file cycles and independent edges between packages both count", (t) => {
  const root = project(t, {
    "a.ts": 'import type {B} from "./b.ts"',
    "b.ts": 'import type {A} from "./a.ts"',
    "packages/foo/package.json":
      '{"name":"foo","exports":"./lib.ts","dependencies":{"bar":"*"}}',
    "packages/bar/package.json":
      '{"name":"bar","exports":"./lib.ts","dependencies":{"foo":"*"}}',
    "packages/foo/lib.ts": "",
    "packages/bar/lib.ts": "",
    "packages/foo/other.ts": 'import "bar"',
    "packages/bar/other.ts": 'import "foo"',
  });
  const r = check(root, { entrypoints: ["**/other.ts"] });
  assert.deepEqual(r.findings.map((x) => x.rule).sort(), [
    "cycle",
    "workspace-cycle",
  ]);
  for (const f of r.findings) assert.equal(f.cycle?.[0], f.cycle?.at(-1));
});
test("aliases, CommonJS and named forwards cannot hide forbidden layers", (t) => {
  const root = project(t, {
    "tsconfig.json": '{"compilerOptions":{"paths":{"@/*":["./src/*"]}}}',
    "src/ui.ts":
      'import {show} from "@/barrel"; require("./server.ts"); import("./" + "server.ts"); import(x);',
    "src/server.ts": "export const secret=1",
    "src/barrel.ts": 'export {secret as show} from "./server.ts"',
    "src/unused.ts": "",
    "src/not-used.test.ts": 'import "./unused.ts"',
  });
  const config = {
    layers: { ui: ["src/ui.ts"], server: ["src/server.ts"] },
    layerImports: { ui: [] },
    entrypoints: ["src/ui.ts"],
  };
  const r = check(root, config);
  assert.deepEqual(r.findings.map((x) => x.rule).sort(), [
    "layer",
    "layer",
    "orphan",
    "re-export",
    "unresolved",
  ]);
  assert.equal(
    r.findings.find((x) => x.rule === "orphan")?.file,
    "src/unused.ts",
  );
});
test("unused exceptions fail, shared aliases respect a local scope and entry points stay public", (t) => {
  const root = project(t, {
    ...workspace,
    "apps/web/view.ts": 'import {value} from "kit"; import "./actions/read.ts"',
    "apps/web/actions/read.ts": 'import "../view.ts"',
  });
  const cfg = {
    entrypoints: ["apps/web/view.ts"],
    exceptions: [
      {
        from: "apps/web/actions/*.ts",
        to: "apps/web/view.ts",
        rule: "directory-visibility" as const,
        reason: "Use the public view.",
      },
    ],
  };
  assert.deepEqual(
    check(root, cfg)
      .findings.map((x) => x.rule)
      .sort(),
    ["broad-export", "cycle", "orphan"],
  );
  assert.ok(
    check(root, {
      ...cfg,
      overrides: [
        { files: ["apps/web/**"], colocation: { ancestorImports: "allow" } },
      ],
    }).findings.some((x) => x.rule === "unused-exception"),
  );
  assert.throws(() =>
    check(root, { exceptions: [{ ...cfg.exceptions[0], reason: " " }] }),
  );
  assert.throws(
    () =>
      check(root, {
        exceptions: [{ ...cfg.exceptions[0], rule: "unused-override" }],
      }),
    /Invalid exception unused-override/,
  );
  assert.throws(() =>
    check(root, { workspaces: { a: ["apps/*"], b: ["apps/api"] } }),
  );
});
test("same-package imports cannot use the public name to avoid colocation", (t) => {
  const root = project(t, {
    "package.json": '{"name":"self","exports":{".":"./root.ts"}}',
    "root.ts": "",
    "a/x.ts": 'import "self"; import "self/private"',
  });
  const r = check(root, { entrypoints: ["a/x.ts"] });
  assert.deepEqual(r.findings.map((f) => f.rule).sort(), [
    "directory-visibility",
    "public-api",
  ]);
});
test("cross-package consumers count even when the manifest uses scoped wildcards", (t) => {
  const root = project(t, {
    "packages/lib/package.json":
      '{"name":"lib","exports":{"./tools/*":"./tools/*.ts"}}',
    "packages/lib/tools/format.ts": "",
    "apps/web/package.json": '{"name":"web"}',
    "apps/web/start.ts": 'import "lib/tools/format"',
  });
  const cfg = {
    entrypoints: ["apps/web/start.ts"],
    exceptions: [
      {
        rule: "dependency" as const,
        from: "apps/web/start.ts",
        to: "lib/tools/format",
        reason: "The build injects this package.",
      },
    ],
  };
  assert.deepEqual(check(root, cfg).findings, []);
});
test("unknown roles and overlapping layers must fail before the scan", (t) => {
  const root = project(t, { "a.ts": "" });
  assert.throws(() => check(root, { applications: ["other"] }));
  assert.throws(() => check(root, { layers: { a: ["*.ts"], b: ["a.ts"] } }));
});
test("type queries and type exports resolve the types condition", (t) => {
  const root = project(t, {
    "packages/types/package.json":
      '{"name":"contracts","exports":{".":{"types":"./types.d.ts"}}}',
    "packages/types/types.d.ts": "export type T=string",
    "apps/web/package.json": '{"dependencies":{"contracts":"*"}}',
    "apps/web/entry.ts":
      'export type {T} from "contracts"; type Value=import /*keep*/ ("contracts").T',
  });
  const r = check(root, { entrypoints: ["apps/web/entry.ts"] });
  assert.equal(r.local, 2);
  assert.deepEqual(r.findings, []);
});
test("parentheses, empty re-exports, type import-equals and syntax errors keep their evidence", (t) => {
  const root = project(t, {
    "package.json": '{"name":"root","dependencies":{"kit":"*"}}',
    "src/main.ts": `export {} from "./gone.ts"
const lazy = () => import(("./lazy.ts"))
import type Kit = require("kit")`,
    "src/lazy.ts": "",
    "src/broken.ts": "\n  const = 1",
    "packages/kit/package.json":
      '{"name":"kit","exports":{".":{"types":"./types.d.ts","default":"./run.js"}}}',
    "packages/kit/types.d.ts": "export {}",
  });
  const r = check(root, { entrypoints: ["src/main.ts", "src/broken.ts"] });
  assert.deepEqual(
    r.findings.filter((f) => f.rule !== "orphan").map((f) => [f.rule, f.file]),
    [
      ["parse", "src/broken.ts"],
      ["unresolved", "src/main.ts"],
    ],
  );
  assert.equal(
    r.findings.find((f) => f.rule === "unresolved")!.target,
    "./gone.ts",
  );
  const parse = r.findings.find((f) => f.rule === "parse")!;
  assert.equal(parse.line, 2);
  assert.ok(parse.column > 1);
});
test("the resolver follows inherited paths, aliases, request conditions and extension substitution", (t) => {
  const root = project(t, {
    "package.json":
      '{"name":"root","imports":{"#svc":{"import":"./src/client.ts","require":"./src/server.ts"}},"dependencies":{"lib":"*"}}',
    "tsconfig.base.json":
      '{"compilerOptions":{"paths":{"@app/*":["./src/*"]}}}',
    "tsconfig.json": '{"extends":"./tsconfig.base.json"}',
    "src/main.ts": `import "@app/missing"
import "./util.js"
const s = require("#svc")
import "lib"`,
    "src/util.ts": "",
    "src/util.js": "",
    "src/client.ts": "",
    "src/server.ts": "",
    "packages/lib/package.json": '{"name":"lib","exports":"./dist/index.js"}',
    "packages/lib/src/index.ts": "",
  });
  const r = check(root, {
    entrypoints: ["src/main.ts"],
    aliases: { lib: "packages/lib/src/index.ts" },
  });
  assert.deepEqual(r.findings.map((f) => [f.rule, f.file, f.target]).sort(), [
    ["orphan", "src/client.ts", undefined],
    ["orphan", "src/util.js", undefined],
    ["unresolved", "src/main.ts", "@app/missing"],
  ]);
});
test("the layer rule applies when application isolation is off", (t) => {
  const root = project(t, {
    "apps/a/package.json": '{"name":"a","dependencies":{"b":"*"}}',
    "apps/a/main.ts": 'import "b"',
    "apps/b/package.json": '{"name":"b","exports":"./main.ts"}',
    "apps/b/main.ts": "",
  });
  const r = check(root, {
    entrypoints: ["apps/*/main.ts"],
    boundaries: { applications: [] },
    rules: { "application-isolation": "off" },
  });
  assert.deepEqual(
    r.findings.map((f) => f.rule),
    ["layer"],
  );
});
test("a blocked wildcard export is not a broad export", (t) => {
  const root = project(t, {
    "packages/kit/package.json":
      '{"name":"kit","exports":{".":"./index.ts","./*":null}}',
    "packages/kit/index.ts": "",
  });
  assert.deepEqual(check(root).findings, []);
});
test("override test patterns add to the defaults", (t) => {
  const root = project(t, {
    "src/main.ts": 'import "./helper.ts"',
    "src/helper.ts": "",
    "src/helper.test.ts": 'import "./helper.ts"',
  });
  const r = check(root, {
    entrypoints: ["src/main.ts"],
    overrides: [{ files: ["**/*.ts"], tests: ["**/*.case.ts"] }],
  });
  assert.deepEqual(r.findings, []);
});
test("a named forward chain that returns to a file under another name is traced", (t) => {
  const root = project(t, {
    "src/page.ts": 'import {foo} from "./core/a.ts"',
    "src/core/a.ts":
      'export {foo} from "./b.ts"\nexport {baz as bar} from "./b.ts"',
    "src/core/b.ts":
      'export {bar as foo} from "./a.ts"\nexport {secret as baz} from "./hidden/x.ts"',
    "src/core/hidden/x.ts": "export const secret = 1",
  });
  const r = check(root, {
    entrypoints: ["src/page.ts"],
    layers: {
      ui: ["src/page.ts"],
      core: ["src/core/*.ts"],
      hidden: ["src/core/hidden/**"],
    },
    layerImports: { ui: ["core"], core: ["hidden"], hidden: [] },
    rules: { cycle: "off" },
  });
  assert.deepEqual(
    r.findings.map((f) => [f.rule, f.file, f.target]),
    [["re-export", "src/page.ts", "src/core/hidden/x.ts"]],
  );
});
test("a cycle exception for one edge keeps the other cycle in the report", (t) => {
  const root = project(t, {
    "src/a.ts": 'import "./b.ts";import "./c.ts"',
    "src/b.ts": 'import "./c.ts"',
    "src/c.ts": 'import "./a.ts"',
  });
  const r = check(root, {
    entrypoints: ["src/a.ts"],
    exceptions: [
      { rule: "cycle", from: "src/a.ts", to: "src/b.ts", reason: "Known." },
    ],
  });
  assert.equal(r.findings.filter((f) => f.rule === "cycle").length, 1);
});
test("an exception for one forwarded hop still reports the next private hop", (t) => {
  const root = project(t, {
    "src/main.ts": 'import {x} from "./barrel.ts"',
    "src/barrel.ts": 'export {x} from "./middle.ts"',
    "src/middle.ts": 'export {x} from "./secret.ts"',
    "src/secret.ts": "export const x = 1",
  });
  const r = check(root, {
    entrypoints: ["src/main.ts"],
    layers: {
      ui: ["src/main.ts"],
      api: ["src/barrel.ts"],
      core: ["src/middle.ts", "src/secret.ts"],
    },
    layerImports: { ui: ["api"], api: ["core"], core: [] },
    exceptions: [
      {
        rule: "re-export",
        from: "src/main.ts",
        to: "src/middle.ts",
        reason: "Known.",
      },
    ],
  });
  assert.deepEqual(
    r.findings.map((f) => [f.rule, f.file, f.target]),
    [["re-export", "src/main.ts", "src/secret.ts"]],
  );
});
test("a TypeScript path to a missing target does not fall back to a workspace or a package", (t) => {
  const root = project(t, {
    "tsconfig.json":
      '{"compilerOptions":{"paths":{"kit":["./missing/kit"],"lib/*/x":["./missing/*"],"*":["./types/*"]}}}',
    "apps/web/package.json": '{"name":"web","dependencies":{"kit":"*"}}',
    "apps/web/main.ts": 'import "kit"\nimport "lib/a/x"\nimport "fs"',
    "packages/kit/package.json": '{"name":"kit","exports":{".":"./index.ts"}}',
    "packages/kit/index.ts": "",
  });
  const r = check(root, { entrypoints: ["apps/web/main.ts"] });
  assert.deepEqual(
    r.findings.filter((f) => f.rule === "unresolved").map((f) => f.target),
    ["kit", "lib/a/x"],
  );
});
test("TypeScript paths from a referenced project apply to its files", (t) => {
  const root = project(t, {
    "tsconfig.json":
      '{"files":[],"references":[{"path":"./tsconfig.app.json"}]}',
    "tsconfig.app.json":
      '{"compilerOptions":{"paths":{"@app/*":["./src/*"]}},"include":["src"]}',
    "src/main.ts": 'import "@app/missing"',
  });
  const r = check(root, { entrypoints: ["src/main.ts"] });
  assert.deepEqual(
    r.findings.map((f) => [f.rule, f.target]),
    [["unresolved", "@app/missing"]],
  );
});
test("a named override with targets turns off only the findings into those targets", (t) => {
  const root = project(t, {
    "src/i18n/text.ts": "export const text = 1",
    "src/ui/button.ts": "export const button = 1",
    "src/page/view.ts": 'import "../i18n/text.ts"; import "../ui/button.ts"',
    "src/page/other.ts": 'import "../i18n/text.ts"',
  });
  const visibility = (overrides: object[]) =>
    check(root, { entrypoints: ["src/page/*.ts"], overrides } as never)
      .findings.filter((f) => f.rule === "directory-visibility")
      .map((f) => [f.file, f.target])
      .sort();
  assert.deepEqual(
    visibility([
      {
        name: "#1 move the text to a shared directory",
        files: ["src/page/view.ts"],
        targets: ["src/i18n/**"],
        rules: { "directory-visibility": "off" },
      },
    ]),
    [
      ["src/page/other.ts", "src/i18n/text.ts"],
      ["src/page/view.ts", "src/ui/button.ts"],
    ],
  );
  assert.deepEqual(
    visibility([
      { files: ["src/**"], rules: { "directory-visibility": "off" } },
      {
        files: ["src/page/view.ts"],
        targets: ["src/ui/**"],
        rules: { "directory-visibility": "error" },
      },
    ]),
    [["src/page/view.ts", "src/ui/button.ts"]],
  );
});
test("an override with targets can change only rules", (t) => {
  const root = project(t, { "a.ts": "" });
  assert.throws(
    () =>
      check(root, {
        overrides: [
          { files: ["a.ts"], targets: ["b.ts"], entrypoints: ["a.ts"] },
        ],
      } as never),
    /targets can change only rules/,
  );
});
test("an import into a generated file needs no directory visibility", (t) => {
  const root = project(t, {
    "migrations/meta/journal.json": "{}",
    "src/database/memory.ts": 'import "../../migrations/meta/journal.json"',
    "src/database/other.ts": 'import "../../migrations/meta/other.json"',
    "migrations/meta/other.json": "{}",
  });
  const r = check(root, {
    entrypoints: ["src/database/*.ts"],
    generated: ["migrations/meta/journal.json"],
  });
  assert.deepEqual(
    r.findings.map((f) => [f.rule, f.file]),
    [["directory-visibility", "src/database/other.ts"]],
  );
});
