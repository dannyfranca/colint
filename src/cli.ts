#!/usr/bin/env node
import { html } from "./report.ts";
import { staged } from "./staged.ts";
import { parseArgs } from "node:util";
import { join, resolve, relative, isAbsolute, posix } from "node:path";
import { randomUUID } from "node:crypto";
import {
  mkdirSync,
  readFileSync,
  renameSync,
  rmSync,
  writeFileSync,
  existsSync,
} from "node:fs";
import {
  Session,
  type Report,
  type Finding,
  type Cache,
  type Plan,
} from "./index.ts";
import { loadPolicy } from "./config.ts";
import { skip } from "./project.ts";
import { inside } from "./visibility.ts";
const help = `colint [check|list|explain ID|plan|report|watch] [options]
--root DIR    Project (default cwd)    --config FILE   TypeScript or JSON policy
--out DIR     Reports (.colint)        --staged        Check the Git index
--workspace DIR | --path PATH | --rule RULE | --cursor OFFSET | --limit N
--json        Bounded JSON             --all           Explicit full output
--fresh       Skip the parse cache     --help          Show usage
Exit status 0 clean, 1 violations, 2 execution error. Filters only change display.`;
async function main() {
  const {
    values: o,
    positionals: [cmd = "check", id, ...extra],
  } = parseArgs({
    options: {
      root: { type: "string" },
      config: { type: "string" },
      out: { type: "string" },
      staged: { type: "boolean" },
      limit: { type: "string" },
      cursor: { type: "string" },
      workspace: { type: "string" },
      path: { type: "string" },
      rule: { type: "string" },
      json: { type: "boolean" },
      all: { type: "boolean" },
      fresh: { type: "boolean" },
      help: { type: "boolean", short: "h" },
    },
    allowPositionals: true,
  });
  if (o.help) {
    console.log(help);
    return;
  }
  if (
    !["check", "plan", "report", "watch", "explain", "list"].includes(cmd) ||
    extra.length ||
    (cmd === "explain") !== !!id ||
    (o.staged && cmd !== "check")
  )
    throw Error(help);
  const root = resolve(o.root ?? "."),
    out = resolve(o.out ?? join(root, ".colint"));
  const report = join(out, "report.json"),
    cacheFile = join(out, "cache.json");
  const limit = Number(o.limit ?? 10),
    cursor = Number(o.cursor ?? 0);
  if (
    !Number.isSafeInteger(limit) ||
    limit < 0 ||
    !Number.isSafeInteger(cursor) ||
    cursor < 0
  )
    throw Error("Invalid page size or cursor");
  // Readers pair report.json with plan.json, so every artifact is written
  // before any rename, and report.json is renamed last.
  function save(files: [string, unknown][]) {
    mkdirSync(out, { recursive: true });
    const staged = files.map(([file, data]) => {
      const path = join(out, file),
        tmp = path + "." + process.pid + ".tmp";
      return { path, tmp, data };
    });
    try {
      for (const { tmp, data } of staged)
        writeFileSync(
          tmp,
          typeof data === "string" ? data : JSON.stringify(data),
          { mode: 0o600 },
        );
      for (const { tmp, path } of staged) renameSync(tmp, path);
    } finally {
      for (const { tmp } of staged) rmSync(tmp, { force: true });
    }
  }
  const filter = (value?: string) => {
    if (value === undefined) return;
    const path = posix
      .normalize(
        (isAbsolute(value) ? relative(root, value) : value).replaceAll(
          "\\",
          "/",
        ),
      )
      .replace(/\/+$/, "");
    return path || ".";
  };
  const pathFilter = filter(o.path),
    workspaceFilter = filter(o.workspace);
  function render(f: Partial<Finding>) {
    const lines = [
      f.id +
        " " +
        f.rule +
        " " +
        f.file +
        ":" +
        f.line +
        (f.target ? " → " + f.target : ""),
      f.message ?? "",
    ];
    if (f.destination) lines.push("Suggested location " + f.destination);
    if (f.consumers) lines.push("Consumers " + f.consumers.join(", "));
    if (f.cycle) lines.push(f.cycle.join(" → "));
    return lines;
  }
  function show(result: Report, info: Record<string, unknown> = {}) {
    const start = id ? 0 : cursor;
    const filtered = result.findings.filter(
      (f) =>
        (!o.rule || f.rule === o.rule) &&
        (!workspaceFilter || f.workspace === workspaceFilter) &&
        (!pathFilter || inside(f.file, pathFilter)) &&
        (!id || id === f.id),
    );
    if (id && !filtered.length)
      throw Error("Unknown finding. Run colint list to see current IDs.");
    const counts: Record<string, number> = {};
    for (const f of filtered) counts[f.rule] = (counts[f.rule] ?? 0) + 1;
    const page: Partial<Finding>[] = [];
    const meta = {
      ...info,
      files: result.files,
      total: result.findings.length,
      matching: filtered.length,
      counts,
      report,
    };
    let used = Buffer.byteLength(JSON.stringify(meta)) + 320;
    for (const f of filtered.slice(start, o.all ? undefined : start + limit)) {
      const cost =
        Buffer.byteLength(o.json ? JSON.stringify(f) : render(f).join("\n")) +
        2;
      if (!o.all && used + cost > 7950) {
        if (!page.length)
          page.push({
            id: f.id,
            rule: f.rule,
            file: f.file.slice(0, 300),
            line: f.line,
            message:
              "Large finding. Use explain " +
              f.id +
              " --all for full evidence.",
          });
        break;
      }
      used += cost;
      page.push(f);
    }
    const next =
      start + page.length < filtered.length ? start + page.length : null;
    if (o.json) {
      console.log(JSON.stringify({ ...meta, findings: page, next }));
      return;
    }
    const lines = [
      result.findings.length +
        " errors in " +
        result.files +
        " files scanned. " +
        filtered.length +
        " match.",
      Object.entries(counts)
        .map(([r, n]) => r + " " + n)
        .join(" | "),
    ];
    for (const f of page) lines.push(...render(f));
    for (const [key, value] of Object.entries(info))
      lines.push(key + " " + value);
    lines.push("Report " + report);
    if (next !== null && page.length)
      lines.push(
        "Next cursor " +
          next +
          ". Run colint list with the same filters and --cursor " +
          next +
          ".",
      );
    console.log(lines.filter(Boolean).join("\n"));
  }
  if (cmd === "list" || cmd === "explain") {
    const saved = JSON.parse(readFileSync(report, "utf8"));
    if (saved.root !== root) throw Error("Report belongs to a different root");
    show(saved);
    return;
  }
  const cache: Cache = new Map();
  if (!o.fresh && !o.staged && existsSync(cacheFile)) {
    try {
      const saved = JSON.parse(readFileSync(cacheFile, "utf8"));
      if (saved.root === root && saved.format === 3)
        for (const [key, value] of saved.entries) cache.set(key, value);
    } catch {}
  }
  function session(dir: string, policy = loadPolicy(dir, o.config)) {
    return new Session(dir, policy.config, cache, policy.files);
  }
  function publish(r: Report, plan?: Plan, page?: string) {
    const generation = randomUUID();
    const files: [string, unknown][] = [];
    if (page) files.push(["report.html", page]);
    if (plan) files.push(["plan.json", { generation, ...plan }]);
    if (!o.staged)
      files.push(["cache.json", { format: 3, root, entries: [...cache] }]);
    files.push(["report.json", { generation, root, staged: !!o.staged, ...r }]);
    save(files);
    show(
      r,
      plan
        ? {
            moves: plan.moves.length,
            updates: plan.updates.length,
            remaining: plan.after.findings.length,
            stable: plan.stable,
            risks: plan.risks.length,
            plan: join(out, "plan.json"),
          }
        : {},
    );
    process.exitCode = r.findings.length ? 1 : 0;
  }
  if (o.staged) {
    publish(
      staged(root, o.config, (dir, cfg) => {
        const policy = loadPolicy(dir, cfg);
        return new Session(dir, policy.config, undefined, policy.files).check();
      }),
    );
    return;
  }
  if (cmd === "watch") {
    const { watch } = await import("chokidar");
    if (inside(root, out))
      throw Error(
        "Use a report folder outside the project path for watch mode.",
      );
    const watched = new Set<string>();
    // Policy helpers and TypeScript configurations can sit in excluded
    // directories or outside the root; explicit targets keep them watched.
    const follow = (files: string[] = []) => {
      const added = files.filter((f) => !watched.has(f));
      for (const f of added) watched.add(f);
      if (added.length) watcher.add(added);
    };
    let policy: ReturnType<typeof loadPolicy> | undefined;
    try {
      policy = loadPolicy(root, o.config);
    } catch (err: any) {
      for (const f of err?.files ?? []) watched.add(f);
      throw err;
    }
    for (const f of policy.files) watched.add(f);
    const watcher = watch([root, ...watched], {
      ignoreInitial: true,
      ignored: (path) =>
        !watched.has(path) &&
        (inside(path, out) ||
          relative(root, path)
            .split("/")
            .some((part) => skip.has(part))),
    });
    let timer: NodeJS.Timeout | undefined;
    const fail = (err: unknown) => {
      clearTimeout(timer);
      console.error(
        "Colint watch stopped. " +
          String((err as Error)?.message ?? err).slice(0, 2000),
      );
      process.exitCode = 2;
      void watcher.close();
    };
    try {
      await new Promise<void>((done, reject) => {
        watcher.once("ready", () => {
          watcher.off("error", reject);
          done();
        });
        watcher.once("error", reject);
      });
    } catch (err) {
      await watcher.close();
      throw err;
    }
    watcher.on("error", fail);
    let current: Session;
    const start = () => {
      try {
        policy = loadPolicy(root, o.config);
      } finally {
        follow(policy?.files);
      }
      current = session(root, policy);
      follow([...current.p.configs]);
    };
    // The initial scan can take long; a policy edit during it has no event,
    // so the policy loads again once the watcher is ready.
    try {
      start();
      publish(current!.check());
    } catch (err) {
      await watcher.close();
      throw err;
    }
    const edits = new Set<string>();
    let rebuild = false;
    watcher.on("all", (kind, path) => {
      const file = relative(root, path);
      if (
        kind !== "change" ||
        !current.sources.has(file) ||
        current.policy.has(file)
      )
        rebuild = true;
      edits.add(file);
      clearTimeout(timer);
      timer = setTimeout(() => {
        try {
          if (rebuild) {
            start();
            publish(current.check());
          } else publish(current.update([...edits]));
          rebuild = false;
        } catch (err: any) {
          follow(err?.files);
          console.error(String(err).slice(0, 2000));
          rebuild = true;
          process.exitCode = 2;
        }
        edits.clear();
      }, 35);
    });
    return;
  }
  const s = session(root);
  if (cmd === "plan" || cmd === "report") {
    const result = s.plan();
    publish(
      result.before,
      result,
      cmd === "report" ? html(result, root) : undefined,
    );
  } else publish(s.check());
}
main().catch((e) => {
  console.error("Colint failed. " + String(e.message).slice(0, 2000));
  process.exitCode = 2;
});
