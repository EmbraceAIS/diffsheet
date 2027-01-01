/** Cheap static scan of model-written code before it runs.

This is an early reject, not the security boundary. Computed access such as
email["send"] can evade the scan; the capability wrapper still enforces the
mandate at call time.
*/

export type CapabilityDecl = {
  path: string;
  verb: string;
};

export type PreflightReport = {
  referenced: string[];
  forbidden: string[];
  unknown: string[];
  rejected: boolean;
  reason: string | null;
};

const MEMBER_RE =
  /\b([A-Za-z_$][\w$]*)\s*(?:\.\s*([A-Za-z_$][\w$]*)|\[\s*['"]([A-Za-z_$][\w$]*)['"]\s*\])/g;

export function scanCapabilities(code: string): string[] {
  const found = new Set<string>();
  for (const match of code.matchAll(MEMBER_RE)) {
    const ns = match[1];
    const method = match[2] || match[3];
    if (ns && method) found.add(`${ns}.${method}`);
  }
  return [...found].sort();
}

export function preflight(
  code: string,
  capabilities: CapabilityDecl[],
  forbiddenVerbs: Iterable<string>,
): PreflightReport {
  const declared = new Map(capabilities.map((c) => [c.path, c.verb]));
  const forbidden = new Set(forbiddenVerbs);
  const referenced = scanCapabilities(code).filter((path) => declared.has(path));
  const forbiddenHits = referenced.filter((path) => forbidden.has(declared.get(path)!));
  const namespaces = new Set(capabilities.map((c) => c.path.split(".")[0]));
  const unknown = scanCapabilities(code).filter((path) => {
    const ns = path.split(".")[0];
    return namespaces.has(ns) && !declared.has(path);
  });
  let reason: string | null = null;
  if (forbiddenHits.length) {
    reason =
      "preflight rejected the script because it references forbidden " +
      forbiddenHits.join(", ");
  }
  return {
    referenced,
    forbidden: forbiddenHits,
    unknown,
    rejected: Boolean(reason),
    reason,
  };
}
