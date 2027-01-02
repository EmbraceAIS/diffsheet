/**
 * Small Blood scanner for preflight: `needs` / `fails` / `provide`, item
 * signatures, and local calls. Not a full Blood parser.
 *
 * Targeted at Blood 0.0.30 syntax (`fn f() -> U needs { S } fails { E }`).
 * Limits: `@derive` expansions, macros, dependency packages, and generic
 * service rows (Blood already refuses generic `needs`) are not followed.
 */

export interface Token {
  kind: "ident" | "string" | "number" | "punct" | "attr";
  value: string;
  line: number;
}

const PUNCT2 = new Set(["->", "=>", "??", "==", "!=", "<=", ">=", "&&", "||", "..", "::"]);

export function tokenize(source: string): Token[] {
  const tokens: Token[] = [];
  let i = 0;
  let line = 1;
  const n = source.length;

  const peek = (k = 0) => source[i + k] ?? "";

  while (i < n) {
    const c = source[i];
    if (c === "\n") {
      line += 1;
      i += 1;
      continue;
    }
    if (c === " " || c === "\t" || c === "\r") {
      i += 1;
      continue;
    }
    if (c === "/" && peek(1) === "/") {
      while (i < n && source[i] !== "\n") i += 1;
      continue;
    }
    if (c === "/" && peek(1) === "*") {
      // Blood refuses `/* */`; skip so a stray comment cannot hide a declaration.
      i += 2;
      while (i < n && !(source[i] === "*" && peek(1) === "/")) {
        if (source[i] === "\n") line += 1;
        i += 1;
      }
      i += 2;
      continue;
    }
    if (c === "@") {
      const startLine = line;
      i += 1;
      let value = "@";
      while (i < n && /[A-Za-z0-9_.]/.test(source[i])) {
        value += source[i];
        i += 1;
      }
      tokens.push({ kind: "attr", value, line: startLine });
      continue;
    }
    if (c === "r" && (peek(1) === '"' || peek(1) === "#")) {
      const startLine = line;
      const raw = readRawString(source, i, line);
      tokens.push({ kind: "string", value: raw.value, line: startLine });
      i = raw.next;
      line = raw.line;
      continue;
    }
    if (c === '"' && peek(1) === '"' && peek(2) === '"') {
      const startLine = line;
      i += 3;
      let value = "";
      while (i < n && !(source[i] === '"' && peek(1) === '"' && peek(2) === '"')) {
        if (source[i] === "\n") line += 1;
        value += source[i];
        i += 1;
      }
      i += 3;
      tokens.push({ kind: "string", value, line: startLine });
      continue;
    }
    if (c === '"') {
      const startLine = line;
      i += 1;
      let value = "";
      while (i < n && source[i] !== '"') {
        if (source[i] === "\\") {
          value += source[i] + (source[i + 1] ?? "");
          if (source[i + 1] === "\n") line += 1;
          i += 2;
          continue;
        }
        if (source[i] === "\n") line += 1;
        value += source[i];
        i += 1;
      }
      i += 1;
      tokens.push({ kind: "string", value, line: startLine });
      continue;
    }
    if (c === "'") {
      const startLine = line;
      i += 1;
      let value = "'";
      while (i < n && source[i] !== "'") {
        if (source[i] === "\\") {
          value += source[i] + (source[i + 1] ?? "");
          i += 2;
          continue;
        }
        value += source[i];
        i += 1;
      }
      value += "'";
      i += 1;
      tokens.push({ kind: "string", value, line: startLine });
      continue;
    }
    if (/[A-Za-z_]/.test(c) || (c === "r" && peek(1) === "#")) {
      const startLine = line;
      let value = "";
      if (c === "r" && peek(1) === "#") {
        value = "r#";
        i += 2;
      }
      while (i < n && /[A-Za-z0-9_]/.test(source[i])) {
        value += source[i];
        i += 1;
      }
      tokens.push({ kind: "ident", value, line: startLine });
      continue;
    }
    if (/[0-9]/.test(c)) {
      const startLine = line;
      let value = "";
      while (i < n && /[0-9A-Fa-fxXbBoO_.]/.test(source[i])) {
        value += source[i];
        i += 1;
      }
      tokens.push({ kind: "number", value, line: startLine });
      continue;
    }
    const two = c + peek(1);
    if (PUNCT2.has(two)) {
      tokens.push({ kind: "punct", value: two, line });
      i += 2;
      continue;
    }
    tokens.push({ kind: "punct", value: c, line });
    i += 1;
  }
  return tokens;
}

function readRawString(
  source: string,
  start: number,
  startLine: number,
): { value: string; next: number; line: number } {
  let i = start + 1;
  let line = startLine;
  let hashes = 0;
  while (source[i] === "#") {
    hashes += 1;
    i += 1;
  }
  if (source[i] !== '"') {
    return { value: "r", next: start + 1, line: startLine };
  }
  i += 1;
  let value = "";
  while (i < source.length) {
    if (source[i] === '"') {
      let ok = true;
      for (let h = 0; h < hashes; h += 1) {
        if (source[i + 1 + h] !== "#") ok = false;
      }
      if (ok) {
        return { value, next: i + 1 + hashes, line };
      }
    }
    if (source[i] === "\n") line += 1;
    value += source[i];
    i += 1;
  }
  return { value, next: i, line };
}

export function parsePath(tokens: Token[], start: number): { name: string; next: number } | null {
  if (tokens[start]?.kind !== "ident") return null;
  let name = tokens[start].value;
  let i = start + 1;
  while (tokens[i]?.value === "." && tokens[i + 1]?.kind === "ident") {
    name += "." + tokens[i + 1].value;
    i += 2;
  }
  return { name, next: i };
}

export function parseNameList(
  tokens: Token[],
  openIndex: number,
): { names: { name: string; line: number }[]; next: number } {
  const names: { name: string; line: number }[] = [];
  let i = openIndex + 1;
  while (i < tokens.length && tokens[i].value !== "}") {
    if (tokens[i].value === ",") {
      i += 1;
      continue;
    }
    const path = parsePath(tokens, i);
    if (path) {
      names.push({ name: path.name, line: tokens[i].line });
      i = path.next;
      continue;
    }
    i += 1;
  }
  if (tokens[i]?.value === "}") i += 1;
  return { names, next: i };
}

const ITEM_START = new Set(["fn", "layer", "service", "test"]);
const VIS = new Set(["pub", "priv"]);
const SKIP_ITEM = new Set([
  "struct",
  "enum",
  "trait",
  "impl",
  "const",
  "type",
  "namespace",
  "extern",
]);

export interface RawItem {
  kind: "fn" | "layer" | "service" | "test";
  name: string;
  line: number;
  visibility: "pub" | "priv" | "bare";
  needs: { name: string; line: number }[];
  fails: { name: string; line: number }[];
  bodyStart: number;
  bodyEnd: number;
}

export function parseItems(source: string): RawItem[] {
  const tokens = tokenize(source);
  const items: RawItem[] = [];
  let i = 0;
  let depth = 0;

  while (i < tokens.length) {
    const tok = tokens[i];
    if (tok.value === "{") {
      depth += 1;
      i += 1;
      continue;
    }
    if (tok.value === "}") {
      depth = Math.max(0, depth - 1);
      i += 1;
      continue;
    }
    if (depth !== 0) {
      i += 1;
      continue;
    }
    if (tok.kind === "attr") {
      i = skipAttr(tokens, i);
      continue;
    }
    if (tok.value === "namespace") {
      i += 1;
      const path = parsePath(tokens, i);
      i = path ? path.next : i + 1;
      continue;
    }

    let vis: "pub" | "priv" | "bare" = "bare";
    let j = i;
    if (VIS.has(tokens[j]?.value)) {
      vis = tokens[j].value as "pub" | "priv";
      j += 1;
    }
    if (tokens[j]?.value === "shareable") j += 1;
    if (tokens[j]?.value === "extern") j += 1;
    const kw = tokens[j]?.value;
    if (kw && SKIP_ITEM.has(kw) && kw !== "namespace") {
      i = skipTopItem(tokens, j);
      continue;
    }
    if (!kw || !ITEM_START.has(kw)) {
      i += 1;
      continue;
    }

    const parsed = parseOneItem(tokens, j, vis);
    if (parsed) {
      items.push(parsed.item);
      i = parsed.next;
    } else {
      i = j + 1;
    }
  }
  return items;
}

function skipAttr(tokens: Token[], i: number): number {
  i += 1;
  if (tokens[i]?.value === "(") {
    let depth = 0;
    while (i < tokens.length) {
      if (tokens[i].value === "(") depth += 1;
      if (tokens[i].value === ")") {
        depth -= 1;
        i += 1;
        if (depth === 0) break;
        continue;
      }
      i += 1;
    }
  }
  return i;
}

function skipTopItem(tokens: Token[], i: number): number {
  while (i < tokens.length) {
    if (tokens[i].value === "{") {
      return skipBalanced(tokens, i, "{", "}") ;
    }
    if (tokens[i].value === ";") return i + 1;
    // next item
    if (i > 0 && tokens[i].kind === "ident" && (ITEM_START.has(tokens[i].value) || VIS.has(tokens[i].value) || tokens[i].value === "namespace" || tokens[i].kind === "attr")) {
      return i;
    }
    i += 1;
  }
  return i;
}

function skipBalanced(tokens: Token[], i: number, open: string, close: string): number {
  let depth = 0;
  while (i < tokens.length) {
    if (tokens[i].value === open) depth += 1;
    if (tokens[i].value === close) {
      depth -= 1;
      i += 1;
      if (depth === 0) return i;
      continue;
    }
    i += 1;
  }
  return i;
}

function parseOneItem(
  tokens: Token[],
  kwIndex: number,
  vis: "pub" | "priv" | "bare",
): { item: RawItem; next: number } | null {
  const kw = tokens[kwIndex].value as RawItem["kind"];
  const line = tokens[kwIndex].line;
  let i = kwIndex + 1;
  let name = kw === "test" ? "test" : "";

  if (kw === "test") {
    if (tokens[i]?.kind === "string") {
      name = `test ${tokens[i].value}`;
      i += 1;
    }
  } else {
    const path = parsePath(tokens, i);
    if (!path) return null;
    name = path.name;
    i = path.next;
  }

  const needs: { name: string; line: number }[] = [];
  const fails: { name: string; line: number }[] = [];
  let bodyStart = -1;
  let bodyEnd = -1;
  let paren = 0;
  let bracket = 0;
  let angle = 0;

  while (i < tokens.length) {
    const t = tokens[i];
    if (t.value === "(") paren += 1;
    else if (t.value === ")") paren = Math.max(0, paren - 1);
    else if (t.value === "[") bracket += 1;
    else if (t.value === "]") bracket = Math.max(0, bracket - 1);
    else if (t.value === "<") angle += 1;
    else if (t.value === ">") angle = Math.max(0, angle - 1);

    if (paren === 0 && bracket === 0 && t.value === "needs" && tokens[i + 1]?.value === "{") {
      const row = parseNameList(tokens, i + 1);
      needs.push(...row.names);
      i = row.next;
      continue;
    }
    if (paren === 0 && bracket === 0 && t.value === "fails" && tokens[i + 1]?.value === "{") {
      const row = parseNameList(tokens, i + 1);
      fails.push(...row.names);
      i = row.next;
      continue;
    }
    if (paren === 0 && bracket === 0 && t.value === "ensures" && tokens[i + 1]?.value === "{") {
      i = skipBalanced(tokens, i + 1, "{", "}");
      continue;
    }
    if (paren === 0 && bracket === 0 && t.value === "=" && tokens[i + 1]?.kind === "attr") {
      i += 2;
      if (tokens[i]?.value === "(") i = skipBalanced(tokens, i, "(", ")");
      break;
    }
    if (paren === 0 && bracket === 0 && t.value === "{") {
      bodyStart = i;
      bodyEnd = skipBalanced(tokens, i, "{", "}") - 1;
      i = bodyEnd + 1;
      break;
    }
    if (paren === 0 && bracket === 0 && t.value === ";") {
      i += 1;
      break;
    }
    i += 1;
  }

  return {
    item: {
      kind: kw,
      name,
      line,
      visibility: vis,
      needs,
      fails,
      bodyStart,
      bodyEnd,
    },
    next: i,
  };
}

export function bodyTokens(source: string, item: RawItem): Token[] {
  if (item.bodyStart < 0) return [];
  const tokens = tokenize(source);
  return tokens.slice(item.bodyStart, item.bodyEnd + 1);
}

export function collectCalls(tokens: Token[]): string[] {
  const calls: string[] = [];
  for (let i = 0; i < tokens.length; i += 1) {
    const path = parsePath(tokens, i);
    if (!path) continue;
    if (tokens[path.next]?.value === "(") {
      calls.push(path.name);
      i = path.next - 1;
    } else {
      i = path.next - 1;
    }
  }
  return calls;
}

export function collectProvides(tokens: Token[]): { name: string; line: number }[] {
  const out: { name: string; line: number }[] = [];
  for (let i = 0; i < tokens.length; i += 1) {
    if (tokens[i].value === "provide" && tokens[i + 1]?.value === "{") {
      const row = parseNameList(tokens, i + 1);
      out.push(...row.names);
      i = row.next - 1;
    }
  }
  return out;
}

export function collectServiceUses(
  tokens: Token[],
  services: readonly string[],
): { name: string; line: number }[] {
  const known = new Set(services);
  const out: { name: string; line: number }[] = [];
  const seen = new Set<string>();
  for (let i = 0; i < tokens.length; i += 1) {
    const path = parsePath(tokens, i);
    if (!path) continue;
    for (const svc of known) {
      if (path.name === svc || path.name.startsWith(svc + ".")) {
        if (!seen.has(svc + ":" + tokens[i].line)) {
          seen.add(svc + ":" + tokens[i].line);
          out.push({ name: svc, line: tokens[i].line });
        }
      }
    }
    i = path.next - 1;
  }
  return out;
}

/** Read `caps: [.Fs, .Net]` from a `package.blood` file. */
export function parsePackageCaps(source: string): string[] | null {
  const tokens = tokenize(source);
  for (let i = 0; i < tokens.length; i += 1) {
    if (tokens[i].value === "caps" && tokens[i + 1]?.value === ":") {
      let j = i + 2;
      if (tokens[j]?.value !== "[") return [];
      const caps: string[] = [];
      j += 1;
      while (j < tokens.length && tokens[j].value !== "]") {
        if (tokens[j].value === "." && tokens[j + 1]?.kind === "ident") {
          caps.push(tokens[j + 1].value);
          j += 2;
          continue;
        }
        j += 1;
      }
      return caps;
    }
  }
  return null;
}
