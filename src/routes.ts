import { matches } from "./config.ts";
export type RouteTree = { root: string; prefix: string };
export function routeTree(
  path: string,
  routes: { roots: string[]; ignorePrefix: string },
): RouteTree | undefined {
  if (!routes.roots.length) return;
  const parts = path.split("/");
  // The router reads one folder, so the outermost matching folder is the root
  // even when a prefixed folder inside it has the same name.
  for (let i = 1; i < parts.length; i++) {
    const root = parts.slice(0, i).join("/");
    if (matches(root, routes.roots))
      return { root, prefix: routes.ignorePrefix };
  }
}
export const segments = (path: string, tree: RouteTree) =>
  path === tree.root ? [] : path.slice(tree.root.length + 1).split("/");
export const ignored = (path: string, tree: RouteTree) =>
  segments(path, tree).some((s) => s.startsWith(tree.prefix));
