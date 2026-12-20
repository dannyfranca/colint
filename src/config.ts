import { z } from "zod";
import pm from "picomatch";
import { readFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";
import { spawnSync } from "node:child_process";
import { pathToFileURL } from "node:url";

export const rules = [
  "application-isolation",
  "layer",
  "public-api",
  "dependency",
  "broad-export",
  "directory-visibility",
  "placement",
  "unnecessary-sharing",
  "orphan",
  "cycle",
  "workspace-cycle",
  "re-export",
  "unresolved",
  "unused-exception",
  "unused-override",
  "parse",
] as const;
export type Rule = (typeof rules)[number];
const list = z.array(z.string().min(1));
const choice = z.enum(["off", "error"]);
const settings = {
  rules: z.partialRecord(z.enum(rules), choice).optional(),
  entrypoints: list.optional(),
  generated: list.optional(),
  tests: list.optional(),
  development: list.optional(),
  aliases: z.record(z.string(), z.string()).optional(),
  colocation: z
    .strictObject({
      sharedDirectories: list.min(1).optional(),
      ancestorImports: z.enum(["allow", "shared-only"]).optional(),
      descendantImports: z.enum(["allow", "deny"]).optional(),
    })
    .optional(),
  routes: z
    .strictObject({
      roots: list.optional(),
      ignorePrefix: z.string().min(1).optional(),
    })
    .optional(),
};
const exception = z.strictObject({
  rule: z.enum(rules),
  from: z.string().min(1),
  to: z.string().min(1),
  reason: z.string().trim().min(1),
});
export const schema = z.strictObject({
  ...settings,
  $schema: z.string().optional(),
  ignore: list.optional(),
  workspaces: z.record(z.string(), list).optional(),
  applications: list.optional(),
  boundaries: z.record(z.string(), list).optional(),
  layers: z.record(z.string(), list).optional(),
  layerImports: z.record(z.string(), list).optional(),
  overrides: z
    .array(
      z.strictObject({
        name: z.string().trim().min(1).optional(),
        files: list.min(1),
        targets: list.min(1).optional(),
        ...settings,
      }),
    )
    .optional(),
  exceptions: z.array(exception).optional(),
  external: list.optional(),
});
export type Config = z.input<typeof schema>;
export function defineConfig(config: Config) {
  return config;
}
export function configPath(root: string, filename?: string) {
  return filename
    ? resolve(filename)
    : ["colint.config.ts", "colint.config.json"]
        .map((f) => resolve(root, f))
        .find((f) => existsSync(f));
}
// A child process gives each load a fresh module graph. Node cannot evict ESM
// modules, so an in-process import keeps stale policies and their helpers.
const loader = `
import { registerHooks } from "node:module";
import { fileURLToPath } from "node:url";
const files = new Set([fileURLToPath(process.argv[1])]);
registerHooks({
  resolve(specifier, context, next) {
    const result = next(specifier, context);
    if (result.url.startsWith("file:") && !result.url.includes("/node_modules/"))
      files.add(fileURLToPath(result.url));
    return result;
  },
});
import { writeSync } from "node:fs";
try {
  const mod = await import(process.argv[1]);
  writeSync(3, JSON.stringify({ config: mod.default ?? mod, files: [...files] }));
} catch (err) {
  writeSync(3, JSON.stringify({ files: [...files] }));
  throw err;
}
`;
export type Policy = { config: Config; path?: string; files: string[] };
export function loadPolicy(root: string, filename?: string): Policy {
  const path = configPath(root, filename);
  if (!path) return { config: {}, files: [] };
  if (path.endsWith(".json"))
    return {
      config: JSON.parse(readFileSync(path, "utf8")),
      path,
      files: [path],
    };
  // The policy can write to stdout, so the result has its own channel.
  const r = spawnSync(
    process.execPath,
    ["--input-type=module", "-e", loader, pathToFileURL(path).href],
    {
      cwd: resolve(root),
      encoding: "utf8",
      maxBuffer: 64 * 1024 * 1024,
      stdio: ["ignore", "pipe", "pipe", "pipe"],
    },
  );
  let result: { config?: Config; files?: string[] } = {};
  try {
    result = JSON.parse(String(r.output?.[3] ?? ""));
  } catch {}
  if (r.status !== 0 || r.error || !result.config) {
    // Watch mode must also see the helpers of a policy that failed to load,
    // so that a repair of one of them starts a new load.
    const err: Error & { files?: string[] } = Error(
      "Cannot load policy " +
        path +
        ". " +
        String(r.stderr || r.error?.message || "No policy result")
          .trim()
          .slice(-2000),
    );
    err.files = result.files ?? [path];
    throw err;
  }
  return { config: result.config, path, files: result.files ?? [path] };
}
export function loadConfig(root: string, filename?: string): Config {
  return loadPolicy(root, filename).config;
}
const matchers = new Map<string, (v: string) => boolean>();
export function matches(file: string, patterns?: string[]) {
  return (
    patterns?.some((pattern) => {
      let m = matchers.get(pattern);
      if (!m) {
        m = pm(pattern, { dot: true, nonegate: true });
        matchers.set(pattern, m);
      }
      return m(file);
    }) ?? false
  );
}
export function validate(input: Config) {
  const cfg = schema.parse(input);
  cfg.workspaces ??= { applications: ["apps/*"], libraries: ["packages/*"] };
  for (const role of cfg.applications ?? [])
    if (!Object.hasOwn(cfg.workspaces, role))
      throw Error("Unknown application role " + role);
  for (const [names, policy] of [
    [cfg.workspaces, cfg.boundaries],
    [cfg.layers, cfg.layerImports],
  ] as const) {
    for (const [from, to] of Object.entries(policy ?? {}))
      for (const name of [from, ...to]) {
        if (!Object.hasOwn(names ?? {}, name))
          throw Error("Unknown group " + name);
      }
  }
  for (const e of cfg.exceptions ?? [])
    if (
      e.rule === "unused-exception" ||
      e.rule === "unused-override" ||
      e.rule === "parse"
    )
      throw Error("Invalid exception " + e.rule);
  for (const o of cfg.overrides ?? [])
    if (
      o.targets &&
      Object.keys(o).some(
        (k) => !["name", "files", "targets", "rules"].includes(k),
      )
    )
      throw Error(
        "Override " +
          (o.name ?? o.files.join(", ")) +
          " with targets can change only rules",
      );
  for (const x of [cfg, ...(cfg.overrides ?? [])]) {
    if (
      x.colocation?.sharedDirectories?.some(
        (s) => s.includes("/") || s === "." || s === "..",
      )
    )
      throw Error("Shared directories must be names");
    if (x.routes?.ignorePrefix?.includes("/"))
      throw Error("The route ignore prefix must be part of a name");
  }
  return cfg;
}
export const defaultTests = [
  "**/*.{test,spec}.*",
  "**/{test,tests,__tests__,e2e}/**",
];
export const defaultDevelopment = ["**/scripts/**", "**/*.config.*"];
export function settingsFor(file: string, cfg: Config) {
  const settings = {
    ...cfg,
    tests: cfg.tests ?? defaultTests,
    development: cfg.development ?? defaultDevelopment,
    rules: { ...cfg.rules },
    aliases: { ...cfg.aliases },
    colocation: { sharedDirectories: ["shared"], ...cfg.colocation },
    // TanStack Router ignores route paths with this prefix by default.
    routes: { roots: [] as string[], ignorePrefix: "-", ...cfg.routes },
  };
  for (const o of cfg.overrides ?? [])
    if (!o.targets && matches(file, o.files)) {
      Object.assign(settings.rules, o.rules);
      Object.assign(settings.aliases, o.aliases);
      Object.assign(settings.colocation, o.colocation);
      Object.assign(settings.routes, o.routes);
      for (const field of [
        "entrypoints",
        "generated",
        "tests",
        "development",
      ] as const)
        if (o[field])
          settings[field] = [...(settings[field] ?? []), ...o[field]!];
    }
  return settings;
}
// A target-scoped override lets two owners split the findings of one file by
// the module that each finding reaches.
export function ruleFor(
  rule: Rule,
  file: string,
  cfg: Config,
  target?: string,
  spec?: string,
) {
  let state = cfg.rules?.[rule],
    override: number | undefined;
  for (const [index, o] of (cfg.overrides ?? []).entries())
    if (
      o.rules?.[rule] &&
      matches(file, o.files) &&
      (!o.targets ||
        matches(target ?? file, o.targets) ||
        (!!spec && matches(spec, o.targets)))
    )
      [state, override] = [o.rules[rule], index];
  return { state, override };
}
