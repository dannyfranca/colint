import { join } from "node:path";
import { cycles } from "./cycles.ts";
import { createHash } from "node:crypto";
import { matches, ruleFor, type Rule } from "./config.ts";
import { type Edge, Project, group } from "./project.ts";
import { visible, home } from "./visibility.ts";
export type Finding = {
  rule: Rule;
  file: string;
  line: number;
  column: number;
  target?: string;
  message: string;
  destination?: string;
  consumers?: string[];
  cycle?: string[];
  override?: { index: number; name?: string; files: string[]; rule: Rule };
  id: string;
  workspace: string;
};
type Data = Omit<Finding, "id" | "workspace" | "line" | "column"> & {
  line?: number;
  column?: number;
};
export class Diagnostics {
  p: Project;
  findings: Finding[] = [];
  used = new Set<number>();
  hidden = new Set<string>();
  ids = new Map<string, number>();
  constructor(p: Project) {
    this.p = p;
  }
  add(data: Data, spec?: string) {
    const { file, rule, target } = data;
    const decision = ruleFor(rule, file, this.p.cfg, target, spec);
    if (decision.state === "off") {
      if (decision.override !== undefined)
        this.hidden.add(decision.override + "\0" + rule);
      return false;
    }
    if (this.exempt(rule, file, target, spec)) return false;
    // Only stale overrides add the last parts, so the IDs of other findings stay stable.
    const key = [
      rule,
      file,
      target ?? "",
      data.destination ?? "",
      ...(data.override
        ? [
            data.override.name ?? data.override.files.join("\0"),
            data.override.rule,
          ]
        : []),
    ].join("\0");
    const n = this.ids.get(key) ?? 0;
    this.ids.set(key, n + 1);
    const id = createHash("sha256")
      .update(key + "\0" + n)
      .digest("hex")
      .slice(0, 16);
    this.findings.push({
      id,
      line: 1,
      column: 1,
      workspace: this.p.owner(file).dir,
      ...data,
    });
    return true;
  }
  exempt(rule: Rule, file: string, target?: string, spec?: string) {
    const idx = this.p.cfg.exceptions?.findIndex(
      (x) =>
        x.rule === rule &&
        matches(file, [x.from]) &&
        (matches(target ?? file, [x.to]) || (!!spec && matches(spec, [x.to]))),
    );
    if (idx === undefined || idx < 0) return false;
    this.used.add(idx);
    return true;
  }
  edge(e: Edge) {
    if (e.external) return;
    const { from: file, to, line, column, spec } = e;
    const report = (data: Data) => this.add(data, spec);
    const at = { file, target: to ?? spec, line, column };
    const p = this.p,
      source = p.owner(file),
      dest = e.workspace,
      cfg = p.cfg;
    const layer = group(file, cfg.layers),
      other = to ? group(to, cfg.layers) : undefined;
    if (
      layer &&
      other &&
      layer !== other &&
      cfg.layerImports?.[layer] &&
      !cfg.layerImports[layer].includes(other)
    )
      report({
        ...at,
        rule: "layer",
        message:
          layer +
          " cannot depend on " +
          other +
          ". Move shared code to a permitted layer.",
      });
    if (dest && dest !== source) {
      const role = source.role,
        otherRole = dest.role;
      const isolated =
        !!otherRole &&
        (cfg.applications ?? ["applications"]).includes(otherRole) &&
        report({
          ...at,
          rule: "application-isolation",
          message:
            "Extract reusable code from application " +
            dest.name +
            " into a library.",
        });
      if (
        !isolated &&
        role &&
        otherRole &&
        cfg.boundaries?.[role] &&
        !cfg.boundaries[role].includes(otherRole)
      ) {
        report({
          ...at,
          rule: "layer",
          message:
            role +
            " cannot depend on " +
            otherRole +
            ". Check workspace roles.",
        });
      }
      const a = source.pkg;
      if (
        ![
          a.dependencies,
          a.peerDependencies,
          a.optionalDependencies,
          p.dev(file) ? a.devDependencies : undefined,
        ].some((m) => m && Object.hasOwn(m, dest.name))
      )
        report({
          ...at,
          rule: "dependency",
          message:
            "Declare " +
            dest.name +
            " in the consuming manifest if the boundary permits it.",
        });
      if (!e.public)
        report({
          ...at,
          rule: "public-api",
          message: "Use a declared public export of " + dest.name + ".",
        });
    }
    if (!to && dest && e.public === false) {
      if (dest === source)
        report({
          ...at,
          rule: "public-api",
          message: "The self reference names a private path.",
        });
      return;
    }
    if (!to) {
      report({
        ...at,
        rule: "unresolved",
        message:
          "Cannot determine the local target of " +
          spec +
          ". Check the import path or configure a resolver.",
      });
      return;
    }
    // A generator, not the team, chooses where a generated file lives.
    if (
      this.p.owner(file) === this.p.owner(to) &&
      !this.p.generated(to) &&
      !visible(file, to, this.p.colocation(file))
    )
      report({
        ...at,
        rule: "directory-visibility",
        message:
          "This dependency is outside the visible scope. Place common code in the nearest shared directory.",
      });
  }
}
export function analyze(
  p: Project,
  files: string[],
  edges: Edge[],
  issues: Data[] = [],
) {
  const d = new Diagnostics(p);
  const used = new Set<string>();
  const inbound = new Map<string, Set<string>>();
  for (const file of p.broad)
    d.add({
      file,
      rule: "broad-export",
      message:
        "Replace the unrestricted wildcard with named or scoped exports.",
    });
  for (const issue of issues) d.add(issue);
  for (const e of edges) {
    d.edge(e);
    if (!e.to) continue;
    if (p.dev(e.from) && !p.dev(e.to)) continue;
    used.add(e.to);
    if (p.owner(e.from) !== p.owner(e.to)) continue;
    let list = inbound.get(e.to);
    if (!list) inbound.set(e.to, (list = new Set()));
    list.add(e.from);
  }
  for (const file of files) {
    if (p.fixed(file)) continue;
    const consumers = [...(inbound.get(file) ?? [])].sort();
    if (!used.has(file) && !p.dev(file))
      d.add({
        file,
        rule: "orphan",
        message:
          "No production consumer. Check for an entry point or remove unused code.",
      });
    const names = [
      ...new Set(
        [...consumers, file].flatMap(
          (c) => p.settings(c).colocation.sharedDirectories,
        ),
      ),
    ];
    const layout = {
      places: (dir: string) => p.places(file, dir, names),
      shared: (dir: string) => p.shared(dir, names),
    };
    const move = home(file, consumers, layout, (c, target) =>
      visible(c, target, p.colocation(c)),
    );
    if (move)
      d.add({
        file,
        consumers,
        ...move,
        message:
          "Place the file in the narrowest scope required by its consumers.",
      });
  }
  for (const workspace of [false, true])
    for (const c of cycles(p, edges, workspace, (a, b) =>
      workspace
        ? d.exempt("workspace-cycle", join(a, "package.json"), b)
        : d.exempt("cycle", a, b),
    ))
      d.add(c);
  forwarded(d, edges);
  for (const [i, e] of (p.cfg.exceptions ?? []).entries())
    if (!d.used.has(i))
      d.add({
        rule: "unused-exception",
        file: e.from,
        target: e.to,
        message:
          "Remove unused exception for " + e.rule + " (" + e.reason + ").",
      });
  // An override that turns off unused-override can only hide the findings of
  // this rule, so those overrides are judged after all others.
  for (const last of [false, true])
    for (const [index, o] of (p.cfg.overrides ?? []).entries())
      for (const [rule, value] of Object.entries(o.rules ?? {}) as [
        Rule,
        string,
      ][])
        if (
          value === "off" &&
          (rule === "unused-override") === last &&
          !d.hidden.has(index + "\0" + rule)
        )
          d.add({
            rule: "unused-override",
            file: o.files[0],
            override: { index, name: o.name, files: o.files, rule },
            message:
              "Remove " +
              rule +
              " from overrides[" +
              index +
              "]" +
              (o.name ? " " + o.name : "") +
              " (" +
              o.files.join(", ") +
              "). It hides no finding.",
          });
  return d.findings.sort(
    (a, b) =>
      a.file.localeCompare(b.file) ||
      a.line - b.line ||
      a.id.localeCompare(b.id),
  );
}

function forwarded(d: Diagnostics, edges: Edge[]) {
  const forwards = new Map<
    string,
    Map<string, { target: string; name: string }>
  >();
  for (const e of edges) {
    if (!e.forward || !e.to) continue;
    let map = forwards.get(e.from);
    if (!map) forwards.set(e.from, (map = new Map()));
    for (const [name, original] of Object.entries(e.forward))
      if (name !== "*" && original !== "*")
        map.set(name, { target: e.to, name: original });
  }
  const p = d.p;
  for (const e of edges) {
    if (!e.to || !forwards.has(e.to) || p.owner(e.from) !== p.owner(e.to))
      continue;
    for (const imported of e.names ?? []) {
      let name = imported,
        current = e.to;
      const seen = new Set<string>();
      while (!seen.has(current + "\0" + name)) {
        seen.add(current + "\0" + name);
        const hop = forwards.get(current)?.get(name);
        if (!hop || p.owner(hop.target) !== p.owner(e.from)) break;
        name = hop.name;
        current = hop.target;
        const layer = group(e.from, p.cfg.layers),
          other = group(current, p.cfg.layers);
        if (
          !visible(e.from, current, p.colocation(e.from)) ||
          (layer &&
            other &&
            layer !== other &&
            p.cfg.layerImports?.[layer] &&
            !p.cfg.layerImports[layer].includes(other))
        ) {
          const reported = d.add({
            rule: "re-export",
            file: e.from,
            target: current,
            line: e.line,
            column: e.column,
            message:
              imported +
              " is forwarded through " +
              e.to +
              " from a restricted module. Extract a permitted contract.",
          });
          if (reported) break;
        }
      }
    }
  }
}
