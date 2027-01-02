import { readdirSync, readFileSync, statSync } from "node:fs";
import { basename, dirname, join, relative, resolve } from "node:path";

import { tryCompilerAssist } from "./compiler.js";
import {
  bodyTokens,
  collectCalls,
  collectProvides,
  collectServiceUses,
  parseItems,
  parsePackageCaps,
} from "./parse.js";
import { expandService, HOST_SERVICES, shortName } from "./services.js";
import type {
  BloodItem,
  DeclaredName,
  ExtractResult,
} from "./types.js";

const LIMITS = [
  "Parser covers `fn` / `layer` / `service` / `test` signatures, `needs`, `fails`, `provide`, and local calls.",
  "`blood map --sig` lists public signatures only, so private helpers are taken from the parser.",
  "`@derive` output, dependency packages, and `blood map` stores are not expanded.",
  "Blood has no imports; qualified calls in the files you pass are followed. Calls into unread packages are not.",
  "Macros do not exist in Blood 0.0.30; `@derive` is compile-time generation and is not executed here.",
  "A compiling `main` may omit services it `provide`s; helpers still declare `needs`. Preflight unions every function.",
];

export interface ExtractOptions {
  useCompiler?: boolean;
}

export function collectBloodFiles(paths: string[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const p of paths) {
    walk(resolve(p), out, seen);
  }
  return out.sort();
}

function walk(path: string, out: string[], seen: Set<string>): void {
  let st;
  try {
    st = statSync(path);
  } catch {
    throw new Error(`cannot read ${path}`);
  }
  if (st.isDirectory()) {
    for (const name of readdirSync(path).sort()) {
      if (name === "target" || name === "node_modules" || name.startsWith(".")) continue;
      walk(join(path, name), out, seen);
    }
    return;
  }
  if (path.endsWith(".blood") && !seen.has(path)) {
    seen.add(path);
    out.push(path);
  }
}

export function extractFromSources(
  sources: { file: string; source: string }[],
  options: ExtractOptions = {},
): ExtractResult {
  const items: BloodItem[] = [];
  let packageCaps: string[] | null = null;

  for (const { file, source } of sources) {
    if (basename(file) === "package.blood") {
      const caps = parsePackageCaps(source);
      if (caps) packageCaps = caps;
      continue;
    }
    const raw = parseItems(source);
    for (const item of raw) {
      const tokens = bodyTokens(source, item);
      const loc = (rows: { name: string; line: number }[]): DeclaredName[] =>
        rows.map((r) => ({ name: r.name, file, line: r.line }));
      const kind =
        item.kind === "fn" && (item.name === "main" || item.name.endsWith(".main"))
          ? "main"
          : item.kind;
      items.push({
        kind,
        name: item.name,
        file,
        line: item.line,
        visibility: item.visibility,
        needs: loc(item.needs),
        fails: loc(item.fails),
        calls: collectCalls(tokens),
        provides: loc(collectProvides(tokens)),
        usedServices: loc(collectServiceUses(tokens, HOST_SERVICES)),
      });
    }
  }

  const byName = indexItems(items);
  for (const item of items) {
    closeNeeds(item, byName, new Set());
  }

  const effectiveNeeds = uniqueDecls(items.flatMap((it) => expandedNeeds(it)));
  const effectiveFails = uniqueDecls(items.flatMap((it) => it.fails));
  const entry =
    items.find((it) => it.kind === "main") ??
    items.find((it) => it.name === "main") ??
    null;

  const files = sources.map((s) => s.file);
  let compiler = null;
  if (options.useCompiler !== false) {
    const pkgDir = findPackageDir(files);
    if (pkgDir) compiler = tryCompilerAssist(pkgDir);
  }

  return {
    files,
    items,
    packageCaps,
    entry,
    effectiveNeeds,
    effectiveFails,
    compiler,
    limits: LIMITS,
  };
}

export function extractFiles(paths: string[], options: ExtractOptions = {}): ExtractResult {
  const files = collectBloodFiles(paths);
  const sources = files.map((file) => ({
    file,
    source: readFileSync(file, "utf8"),
  }));
  // Also pick up a nearby package.blood when the caller passed a directory or main.blood.
  for (const p of paths) {
    const abs = resolve(p);
    const dir = statSync(abs).isDirectory() ? abs : dirname(abs);
    const pkg = join(dir, "package.blood");
    try {
      if (statSync(pkg).isFile() && !sources.some((s) => s.file === pkg)) {
        sources.push({ file: pkg, source: readFileSync(pkg, "utf8") });
      }
    } catch {
      /* no manifest */
    }
  }
  return extractFromSources(sources, options);
}

function findPackageDir(files: string[]): string | null {
  for (const file of files) {
    const dir = dirname(file);
    try {
      if (statSync(join(dir, "package.blood")).isFile()) return dir;
    } catch {
      /* continue */
    }
  }
  return null;
}

function indexItems(items: BloodItem[]): Map<string, BloodItem> {
  const map = new Map<string, BloodItem>();
  for (const item of items) {
    if (item.kind === "service") continue;
    map.set(item.name, item);
    map.set(shortName(item.name), item);
  }
  return map;
}

function closeNeeds(
  item: BloodItem,
  byName: Map<string, BloodItem>,
  stack: Set<string>,
): void {
  if (stack.has(item.name)) return;
  stack.add(item.name);
  const extra: DeclaredName[] = [];
  for (const call of item.calls) {
    const callee = byName.get(call) ?? byName.get(shortName(call));
    if (!callee || callee === item) continue;
    closeNeeds(callee, byName, stack);
    extra.push(...callee.needs);
    extra.push(...callee.usedServices);
  }
  item.needs = uniqueDecls([...item.needs, ...extra]);
  stack.delete(item.name);
}

function expandedNeeds(item: BloodItem): DeclaredName[] {
  const out: DeclaredName[] = [];
  for (const need of [...item.needs, ...item.usedServices]) {
    for (const name of expandService(need.name)) {
      out.push({ ...need, name });
    }
  }
  return out;
}

function uniqueDecls(rows: DeclaredName[]): DeclaredName[] {
  const seen = new Set<string>();
  const out: DeclaredName[] = [];
  for (const row of rows) {
    const key = row.name;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(row);
  }
  return out.sort((a, b) => a.name.localeCompare(b.name));
}

export function relativeFiles(files: string[], root: string): string[] {
  return files.map((f) => relative(root, f) || f);
}
