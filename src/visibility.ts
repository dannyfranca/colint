import { dirname } from "node:path";
export const inside = (file: string, dir: string) =>
  dir === "." || file === dir || file.startsWith(dir + "/");
export function ancestor(a: string, b: string) {
  while (!inside(b, a)) a = dirname(a);
  return a;
}
type Policy = {
  shared: (dir: string) => boolean;
  ancestorImports?: string;
  descendantImports?: string;
};
export function visible(from: string, to: string, policy: Policy) {
  const d = dirname(from),
    t = dirname(to);
  if (d === t) return true;
  if (inside(t, d)) return policy.descendantImports !== "deny";
  if (inside(d, t) && policy.ancestorImports === "allow") return true;
  const common = ancestor(d, t);
  const branch = t.slice(common === "." ? 0 : common.length + 1).split("/")[0];
  return (
    t !== common &&
    policy.shared(common === "." ? branch : common + "/" + branch)
  );
}
function between(top: string, dir: string) {
  const out: string[] = [];
  while (dir !== top && inside(dir, top)) {
    out.push(dir);
    dir = dirname(dir);
  }
  return out;
}
const depth = (d: string) => (d === "." ? 0 : d.split("/").length);
/** Where a file can live in a folder, and which folders are shared. */
export type Layout = {
  places: (dir: string) => string[];
  shared: (dir: string) => boolean;
};
export function home(
  file: string,
  users: string[],
  layout: Layout,
  sees: (user: string, target: string) => boolean,
) {
  if (!users.length) return;
  const current = dirname(file),
    dirs = users.map((f) => dirname(f)),
    common = dirs.reduce(ancestor);
  const valid = (target: string) => users.every((u) => sees(u, target));
  // Consumers can have different policies, so each candidate must pass the
  // visibility check of every consumer; the shallowest valid place wins.
  const deeper = [...new Set(dirs.flatMap((d) => between(common, d)))].sort(
    (a, b) => depth(a) - depth(b) || a.localeCompare(b),
  );
  const dest = [common, ...deeper].flatMap(layout.places).find(valid);
  if (!dest || dest === file) return;
  if (!valid(file)) return { rule: "placement" as const, destination: dest };
  const parts = current.split("/");
  const idx = parts.findIndex((_, i) => {
    const dir = parts.slice(0, i + 1).join("/");
    return layout.shared(dir) && !inside(common, dir);
  });
  if (idx >= 0) {
    const scope = parts.slice(0, idx).join("/") || ".";
    if (scope === common && !valid(layout.places(common)[0])) return;
    if (inside(common, scope))
      return { rule: "unnecessary-sharing" as const, destination: dest };
  }
  if (inside(common, current) && common !== current)
    return { rule: "placement" as const, destination: dest };
}
