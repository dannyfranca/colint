import { test } from "node:test";
import { createRequire } from "node:module";
import { execFileSync, spawnSync } from "node:child_process";
import {
  writeFileSync,
  readFileSync,
  realpathSync,
  symlinkSync,
} from "node:fs";
import { resolve } from "node:path";
import assert from "node:assert/strict";
import { project } from "./fixture.ts";
import { loadPolicy } from "./config.ts";
import { Session } from "./index.ts";
const cli = resolve("src/cli.ts");
const require = createRequire(import.meta.url);
function run(cwd: string, ...args: string[]) {
  const r = spawnSync(process.execPath, [cli, ...args], {
    cwd,
    encoding: "utf8",
  });
  return { out: r.stdout, err: r.stderr, status: r.status };
}
test("check, list and explain bound the output without truncating the report", (t) => {
  const root = project(
    t,
    Object.fromEntries(
      Array.from({ length: 200 }, (_, i) => [
        "src/" + i + ".ts",
        'import "./missing"',
      ]),
    ),
  );
  const r = run(root, "check", "--json");
  assert.equal(r.status, 1, r.err);
  assert.ok(r.out.length <= 8192);
  const { total, next, findings } = JSON.parse(r.out);
  assert.equal(total, 400);
  assert.equal(findings.length, 10);
  assert.equal(
    JSON.parse(readFileSync(root + "/.colint/report.json", "utf8")).findings
      .length,
    total,
  );
  const page = JSON.parse(
    run(root, "list", "--cursor", String(next), "--json", "--limit", "2").out,
  );
  assert.equal(page.findings.length, 2);
  assert.notEqual(page.findings[0].id, findings[0].id);
  assert.match(
    run(root, "explain", findings[0].id).out,
    new RegExp(findings[0].file),
  );
  assert.equal(run(root, "check", "--invalid").status, 2);
});
test("the parse cache is reused only by the Colint version that wrote it", (t) => {
  const root = project(t, {
    "package.json": '{"version":"9.9.9"}',
    "start.ts": 'const path = "./missing.ts"; import.meta.resolve(path);',
    "colint.config.json": '{"entrypoints":["start.ts"]}',
  });
  const fresh = run(root, "check", "--fresh", "--json");
  assert.equal(fresh.status, 1, fresh.err);
  const expected = JSON.parse(fresh.out);
  assert.ok(
    expected.findings.some((f: { rule: string }) => f.rule === "unresolved"),
  );

  const file = root + "/.colint/cache.json";
  const saved = JSON.parse(readFileSync(file, "utf8"));
  const entry = saved.entries.find(([path]: [string]) => path === "start.ts");
  assert.ok(entry);
  // Keep the file identity unchanged, but simulate the old parser missing its edge.
  entry[1].item.requests = [];
  for (const metadata of [
    { version: "0.0.0" },
    { version: undefined },
    { format: 4 },
  ]) {
    writeFileSync(file, JSON.stringify({ ...saved, ...metadata }));
    const r = run(root, "check", "--json");
    assert.equal(r.status, fresh.status, r.err + r.out);
    assert.deepEqual(JSON.parse(r.out), expected);
    const rewritten = JSON.parse(readFileSync(file, "utf8"));
    assert.equal(typeof rewritten.version, "string");
    assert.equal(rewritten.version, saved.version);
    assert.notEqual(rewritten.version, "9.9.9");
    assert.notEqual(
      rewritten.format,
      4,
      "older releases must reject the new cache",
    );
  }

  writeFileSync(file, JSON.stringify(saved));
  assert.equal(run(root, "check", "--json").status, 0);
});
test("the Git index excludes worktree fixes and unstaged breakage", (t) => {
  const root = project(t, {
    "start.ts": 'import "./missing.ts"',
    "colint.config.json": '{"entrypoints":["start.ts"]}',
  });
  const git = (...args: string[]) => execFileSync("git", args, { cwd: root });
  git("init", "-q");
  git("add", ".");
  writeFileSync(root + "/start.ts", "");
  assert.equal(run(root, "check", "--staged").status, 1);
  git("add", "start.ts");
  writeFileSync(root + "/start.ts", 'import "./unstaged"');
  const r = run(root, "check", "--staged");
  assert.equal(r.status, 0, r.err);
  assert.match(readFileSync(root + "/start.ts", "utf8"), /unstaged/);
});
test("an offline report includes the full simulation and escapes imported text", (t) => {
  const root = project(t, {
    "src/page.ts": "import './shared/util.ts';import './</script>'",
    "src/shared/util.ts": "",
    "colint.config.ts": 'export default {entrypoints:["src/page.ts"]}',
  });
  const r = run(root, "report");
  assert.equal(r.status, 1, r.err);
  const html = readFileSync(root + "/.colint/report.html", "utf8");
  assert.ok(html.includes("src/util.ts"));
  assert.ok(html.includes("./\\u003c/script>"));
  assert.ok(!html.includes("./</script>"));
});
test(
  "watch refreshes the unchanged owner after an import is deleted",
  { timeout: 7000 },
  async (t) => {
    const { spawn } = await import("node:child_process");
    const { createInterface } = await import("node:readline");
    const root = project(t, {
      "a/x.ts": 'import "../shared/util.ts"',
      "b/y.ts": 'import "../shared/util.ts"',
      "shared/util.ts": "",
      "colint.config.ts": 'export default {entrypoints:["a/x.ts","b/y.ts"]}',
    });
    const child = spawn(process.execPath, [cli, "watch", "--json"], {
      cwd: root,
    });
    t.after(() => {
      child.kill();
    });
    const lines = createInterface({ input: child.stdout })[
      Symbol.asyncIterator
    ]();
    assert.equal(JSON.parse((await lines.next()).value!).total, 0);
    writeFileSync(root + "/b/y.ts", "");
    assert.equal(
      JSON.parse((await lines.next()).value!).findings[0].destination,
      "a/util.ts",
    );
    writeFileSync(
      root + "/colint.config.ts",
      'export default {entrypoints:["a/x.ts","b/y.ts","shared/util.ts"]}',
    );
    assert.equal(JSON.parse((await lines.next()).value!).total, 0);
  },
);
test("the index can resolve TypeScript paths into workspace dependencies", (t) => {
  const root = project(t, {
    "tsconfig.json":
      '{"compilerOptions":{"paths":{"example":["./packages/data/node_modules/example/index.d.ts"]}}}',
    "app.ts": 'import type {X} from "example"',
    "packages/data/package.json": '{"name":"data"}',
    "packages/data/node_modules/example/index.d.ts": "export type X=string",
    ".gitignore": "node_modules/\n.colint/",
    "colint.config.json": '{"entrypoints":["app.ts"]}',
  });
  execFileSync("git", ["init", "-q"], { cwd: root });
  execFileSync("git", ["add", "."], { cwd: root });
  for (const opts of [[], ["--staged"]]) {
    const r = run(root, "check", ...opts);
    assert.equal(r.status, 0, r.err + r.out);
  }
});
test("filters accept equivalent paths and each run writes one generation", (t) => {
  const long = "x".repeat(120);
  const root = project(t, {
    ...Object.fromEntries(
      Array.from({ length: 60 }, (_, i) => [
        "src/" + long + i + ".ts",
        'import "./missing-' + long + '"',
      ]),
    ),
    "other/b.ts": 'import "./gone"',
  });
  const text = run(root, "check");
  assert.equal(text.status, 1, text.err);
  assert.ok(text.out.length <= 8192, String(text.out.length));
  for (const path of ["src", "./src/", root + "/src"]) {
    const r = run(root, "list", "--path", path, "--json");
    assert.equal(r.status, 0, r.err);
    const page = JSON.parse(r.out);
    assert.equal(page.matching, 120);
    assert.ok(page.findings.every((f: any) => f.file.startsWith("src/")));
  }
  assert.equal(run(root, "plan").status, 1);
  const read = (f: string) =>
    JSON.parse(readFileSync(root + "/.colint/" + f, "utf8")).generation;
  assert.equal(read("report.json"), read("plan.json"));
  run(root, "check");
  assert.notEqual(read("report.json"), read("plan.json"));
  const watch = run(root, "watch", "--out", resolve(root, ".."));
  assert.equal(watch.status, 2);
  assert.match(watch.err, /outside the project/);
});
test("a TypeScript policy reloads with the files that it imports", async (t) => {
  const root = project(t, {
    "colint.config.mts":
      'import {rules} from "./policy/rules.ts"\nexport default {rules}',
    "policy/rules.ts": 'export const rules = {orphan: "off"}',
  });
  const policy = root + "/colint.config.mts";
  const first = loadPolicy(root, policy);
  assert.deepEqual(first.config.rules, { orphan: "off" });
  assert.ok(first.files.includes(realpathSync(root + "/policy/rules.ts")));
  writeFileSync(
    root + "/policy/rules.ts",
    'export const rules = {orphan: "error"}',
  );
  assert.deepEqual(loadPolicy(root, policy).config.rules, { orphan: "error" });
  writeFileSync(root + "/policy/rules.ts", "export const = 1");
  assert.throws(() => loadPolicy(root, policy), /Cannot load policy/);
});
test("the staged check uses the committed tree, rejects a subfolder root and accepts source symlinks", (t) => {
  const { mkdirSync, existsSync } = require("node:fs");
  const { tmpdir } = require("node:os");
  const root = project(t, {
    "start.ts": 'import "./lib.ts"',
    "lib.ts": "",
    "later.ts": "",
    "policy.json": '{"entrypoints":["start.ts"]}',
    "sub/keep.ts": "",
  });
  symlinkSync("policy.json", root + "/colint.config.json");
  const git = (...args: string[]) => execFileSync("git", args, { cwd: root });
  git("init", "-q");
  git("add", "start.ts", "lib.ts", "policy.json", "colint.config.json");
  git("add", "-N", "later.ts");
  git("update-index", "--skip-worktree", "start.ts");
  const stale = tmpdir() + "/colint-index-999999999-test";
  mkdirSync(stale, { recursive: true });
  const r = run(root, "check", "--staged");
  assert.equal(r.status, 0, r.err + r.out);
  assert.ok(!existsSync(stale));
  assert.equal(run(root + "/sub", "check", "--staged").status, 2);
  symlinkSync("lib.ts", root + "/link.ts");
  git("add", "link.ts");
  const link = run(root, "check", "--staged");
  assert.equal(link.status, 0, link.err + link.out);
});
test("the staged check reads the staged policy through an absolute symlink", (t) => {
  const root = project(t, {
    "start.ts": "",
    "policy.json": '{"entrypoints":["start.ts"]}',
  });
  symlinkSync(root + "/policy.json", root + "/colint.config.json");
  const git = (...args: string[]) => execFileSync("git", args, { cwd: root });
  git("init", "-q");
  git("add", ".");
  writeFileSync(root + "/policy.json", '{"unknown":1}');
  const r = run(root, "check", "--staged");
  assert.equal(r.status, 0, r.err + r.out);
});
test("display filters and cursors do not change the result or the status", (t) => {
  const root = project(t, {
    "colint.config.ts":
      'console.log("policy log"); export default {entrypoints:["a.ts"]}',
    "a.ts": 'import "./missing"',
    "b.ts": 'import "./missing"',
  });
  const all = JSON.parse(run(root, "check", "--json").out);
  assert.equal(all.total, 3);
  const hidden = run(root, "check", "--rule", "cycle", "--json");
  assert.equal(hidden.status, 1, hidden.err);
  assert.equal(JSON.parse(hidden.out).matching, 0);
  const id = all.findings[0].id;
  const one = run(root, "explain", id, "--cursor", "1", "--json");
  assert.equal(one.status, 0, one.err);
  assert.deepEqual(
    JSON.parse(one.out).findings.map((f: { id: string }) => f.id),
    [id],
  );
  const moved = project(t, {
    "colint.config.json": '{"entrypoints":["a/x.ts"]}',
    "a/x.ts": 'import "../b/y.ts"',
    "b/y.ts": "",
  });
  const plan = run(moved, "plan", "--json");
  assert.equal(plan.status, 1, plan.err);
  assert.equal(JSON.parse(plan.out).remaining, 0);
});
test(
  "watch stops when it cannot write the first report",
  { timeout: 7000 },
  (t) => {
    const { mkdtempSync } = require("node:fs");
    const { tmpdir } = require("node:os");
    const root = project(t, { "a.ts": "" });
    const dir = mkdtempSync(tmpdir() + "/colint-out-");
    t.after(() => require("node:fs").rmSync(dir, { recursive: true }));
    writeFileSync(dir + "/file", "");
    const r = spawnSync(
      process.execPath,
      [cli, "watch", "--out", dir + "/file"],
      { cwd: root, encoding: "utf8", timeout: 5000 },
    );
    assert.equal(r.signal, null);
    assert.equal(r.status, 2, r.stderr);
  },
);
test("a source symlink in a Git inventory is not an orphan", (t) => {
  const root = project(t, {
    "colint.config.json": '{"entrypoints":["start.ts"]}',
    "start.ts": 'import "./lib.ts"',
    "lib.ts": "",
  });
  symlinkSync("lib.ts", root + "/link.ts");
  execFileSync("git", ["init", "-q"], { cwd: root });
  execFileSync("git", ["add", "."], { cwd: root });
  const r = run(root, "check", "--json");
  assert.equal(r.status, 0, r.err + r.out);
});
test(
  "watch reloads a policy helper outside the project",
  { timeout: 7000 },
  async (t) => {
    const { spawn } = await import("node:child_process");
    const { createInterface } = await import("node:readline");
    const { mkdtempSync, rmSync } = require("node:fs");
    const { tmpdir } = require("node:os");
    const outside = mkdtempSync(tmpdir() + "/colint-helper-");
    t.after(() => rmSync(outside, { recursive: true }));
    writeFileSync(
      outside + "/rules.ts",
      'export const rules = {orphan:"off",unresolved:"off"}',
    );
    const root = project(t, {
      "a.ts": "",
      "b.ts": "",
      "colint.config.ts":
        'import {rules} from "' +
        outside +
        '/rules.ts"; export default {entrypoints:["a.ts"], rules}',
    });
    const child = spawn(
      process.execPath,
      [cli, "watch", "--json", "--out", outside + "/out"],
      { cwd: root },
    );
    t.after(() => {
      child.kill();
    });
    const lines = createInterface({ input: child.stdout })[
      Symbol.asyncIterator
    ]();
    assert.equal(JSON.parse((await lines.next()).value!).total, 0);
    writeFileSync(
      outside + "/rules.ts",
      'export const rules = {unresolved:"off"}',
    );
    assert.equal(JSON.parse((await lines.next()).value!).total, 1);
  },
);
test("the CLI reads the root, policy and report folder from options", (t) => {
  const { mkdtempSync, rmSync } = require("node:fs");
  const { tmpdir } = require("node:os");
  const root = project(t, {
    "a.ts": "",
    "b.ts": "",
    "policies/strict.json": '{"entrypoints":["a.ts"]}',
  });
  const cwd = mkdtempSync(tmpdir() + "/colint-cwd-");
  t.after(() => rmSync(cwd, { recursive: true }));
  const config = require("node:path").relative(
    cwd,
    root + "/policies/strict.json",
  );
  const opts = ["--root", root, "--config", config, "--out", "reports"];
  const r = run(cwd, "check", ...opts, "--json");
  assert.equal(r.status, 1, r.err);
  const { findings } = JSON.parse(r.out);
  assert.deepEqual(
    findings.map((f: { file: string }) => f.file),
    ["b.ts"],
  );
  const saved = JSON.parse(readFileSync(cwd + "/reports/report.json", "utf8"));
  assert.equal(saved.root, realpathSync(root));
  const list = run(cwd, "list", ...opts, "--json");
  assert.equal(JSON.parse(list.out).findings[0].id, findings[0].id);
  assert.equal(run(cwd, "explain", findings[0].id, ...opts).status, 0);
});
test("an override that hides no finding of a rule it turns off is reported", (t) => {
  const policy = (overrides: unknown[]) =>
    JSON.stringify({ entrypoints: ["a/x.ts", "b/y.ts"], overrides });
  const root = project(t, {
    "a/x.ts": 'import "./missing"',
    "b/y.ts": "",
    "colint.config.json": policy([
      { files: ["a/**"], rules: { unresolved: "off", orphan: "off" } },
      { files: ["b/**", "c/**"], rules: { unresolved: "off" } },
    ]),
  });
  const r = run(root, "check", "--json");
  assert.equal(r.status, 1, r.err);
  const stale = JSON.parse(r.out).findings.filter(
    (f: { rule: string }) => f.rule === "unused-override",
  );
  assert.deepEqual(
    stale.map((f: any) => [f.file, f.override]),
    [
      ["a/**", { index: 0, files: ["a/**"], rule: "orphan" }],
      ["b/**", { index: 1, files: ["b/**", "c/**"], rule: "unresolved" }],
    ],
  );
  assert.match(stale[0].message, /orphan/);
  assert.match(stale[0].message, /overrides\[0\]/);
  assert.match(stale[1].message, /b\/\*\*, c\/\*\*/);
  assert.equal(new Set(stale.map((f: any) => f.id)).size, 2);
  writeFileSync(
    root + "/colint.config.json",
    policy([{ files: ["a/**"], rules: { unresolved: "off" } }]),
  );
  assert.equal(run(root, "check").status, 0);
});
test("only the last override that turns a rule off for a file hides its finding", (t) => {
  const root = project(t, {
    "a/x.ts": 'import "./missing"',
    "colint.config.json": JSON.stringify({
      entrypoints: ["a/x.ts"],
      overrides: [
        { files: ["a/**"], rules: { unresolved: "off" } },
        { files: ["a/x.ts"], rules: { unresolved: "off" } },
      ],
    }),
  });
  const r = run(root, "check", "--json");
  assert.equal(r.status, 1, r.err);
  assert.deepEqual(
    JSON.parse(r.out).findings.map((f: any) => [f.rule, f.override?.index]),
    [["unused-override", 0]],
  );
});
test("a page size of zero prints only the summary", (t) => {
  const root = project(t, {
    "a/x.ts": 'import "./missing"',
    "colint.config.json": '{"entrypoints":["a/x.ts"]}',
  });
  const text = run(root, "check", "--limit", "0");
  assert.equal(text.status, 1, text.err);
  assert.match(text.out, /^1 errors in 1 files scanned\. 1 match\./);
  assert.doesNotMatch(text.out, /missing|Next cursor/);
  const json = run(root, "check", "--limit", "0", "--json");
  assert.equal(json.status, 1, json.err);
  const page = JSON.parse(json.out);
  assert.deepEqual([page.total, page.findings, page.next], [1, [], 0]);
  writeFileSync(root + "/a/x.ts", "");
  assert.equal(run(root, "check", "--limit", "0").status, 0);
  assert.equal(run(root, "check", "--limit", "-1").status, 2);
});
test("a target-scoped override is stale when no finding reaches its targets", (t) => {
  const root = project(t, {
    "a/x.ts": 'import "./missing"',
    "colint.config.json": JSON.stringify({
      entrypoints: ["a/x.ts"],
      overrides: [
        {
          name: "issue 7",
          files: ["a/**"],
          targets: ["./missing"],
          rules: { unresolved: "off" },
        },
        {
          name: "issue 8",
          files: ["a/**"],
          targets: ["./gone"],
          rules: { unresolved: "off" },
        },
      ],
    }),
  });
  const r = run(root, "check", "--json");
  assert.equal(r.status, 1, r.err);
  const [stale, ...rest] = JSON.parse(r.out).findings;
  assert.deepEqual(rest, []);
  assert.equal(stale.override.name, "issue 8");
  assert.match(stale.message, /overrides\[1\] issue 8 \(a\/\*\*\)/);
});
test("the plan of a TanStack route tree moves modules into prefixed folders only", (t) => {
  const root = project(t, {
    "colint.config.json":
      '{"routes":{"roots":["src/routes"]},"colocation":{"descendantImports":"deny"}}',
    "src/routes/__root.tsx": 'import "../shell/top-bar.tsx"',
    "src/routes/_authed.tsx": "",
    "src/routes/_authed/billing.tsx":
      'import "../../billing/panel.tsx";import "../../format.ts";import "../../shared/total.ts"',
    "src/routes/_authed/settings.tsx": 'import "../../shared/head.ts"',
    "src/routes/index.tsx": 'import "../shared/head.ts"',
    "src/billing/panel.tsx": 'import "./card.tsx"',
    "src/billing/card.tsx": "",
    "src/format.ts": "",
    "src/shared/head.ts": "",
    "src/shared/total.ts": "",
    "src/shell/top-bar.tsx": "",
  });
  const r = run(root, "plan");
  assert.equal(r.status, 1, r.err);
  const plan = JSON.parse(readFileSync(root + "/.colint/plan.json", "utf8"));
  assert.deepEqual(plan.moves, [
    {
      from: "src/billing/card.tsx",
      to: "src/routes/_authed/-billing/card.tsx",
    },
    {
      from: "src/billing/panel.tsx",
      to: "src/routes/_authed/-billing/panel.tsx",
    },
    { from: "src/format.ts", to: "src/routes/_authed/-billing/format.ts" },
    { from: "src/shared/head.ts", to: "src/routes/-shared/head.ts" },
    { from: "src/shared/total.ts", to: "src/routes/_authed/-billing/total.ts" },
    {
      from: "src/shell/top-bar.tsx",
      to: "src/routes/-shell/top-bar.tsx",
      note: "The new folder src/routes/-shell holds only this file. Colint names it after the current folder of the file, because no consumer route in src/routes uses another prefixed folder.",
    },
  ]);
  assert.equal(plan.stable, true);
  assert.deepEqual(plan.after.findings, []);
});
test("a project that is reached through a symbolic link gives the same result", (t) => {
  const root = realpathSync(
    project(t, {
      "colint.config.mts": 'import "./policy.ts"\nexport default {}',
      "policy.ts": "",
      "src/a/private.ts": "export const x=1",
      "src/b/page.ts": 'import "../a/private.ts"',
    }),
  );
  const link = project(t, {}) + "/link";
  symlinkSync(root, link);
  const config = ["--config", link + "/colint.config.mts"];
  const direct = JSON.parse(run(root, "check", "--json", ...config).out);
  assert.ok(
    direct.findings.some((f: any) => f.rule === "directory-visibility"),
  );
  const linked = run(root, "check", "--root", link, "--json", ...config);
  assert.deepEqual(JSON.parse(linked.out), direct, linked.err);
  const list = (path: string) =>
    JSON.parse(run(root, "list", "--root", link, "--path", path, "--json").out)
      .matching;
  for (const base of [root, link]) {
    assert.equal(list(base), direct.total);
    assert.equal(list(base + "/src/b"), list("src/b"));
  }
  assert.ok(list("src/b") > 0);
  const { config: policy, files } = loadPolicy(link, config[1]);
  const session = new Session(link, policy, undefined, files);
  assert.throws(() => session.update(["colint.config.mts"]), /new session/);
  assert.throws(() => session.update(["policy.ts"]), /new session/);
});
