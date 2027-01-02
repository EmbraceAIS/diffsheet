import { extractFiles, extractFromSources } from "./extract.js";
import { kebab, lookupService } from "./mapping.js";
import { loadMandateFile, parseMandate } from "./mandate.js";
import type {
  CheckResult,
  DeclaredName,
  ExtractResult,
  Mandate,
  MappedNeed,
  PreflightRecord,
  Verdict,
} from "./types.js";

export interface CheckOptions {
  files?: string[];
  sources?: { file: string; source: string }[];
  mandate: Mandate | string | unknown;
  useCompiler?: boolean;
}

export function checkBlood(options: CheckOptions): CheckResult {
  const mandate = resolveMandate(options.mandate);
  const extract = options.sources
    ? extractFromSources(options.sources, { useCompiler: options.useCompiler })
    : extractFiles(options.files ?? [], { useCompiler: options.useCompiler });
  return checkExtracted(extract, mandate);
}

export function checkExtracted(extract: ExtractResult, mandate: Mandate): CheckResult {
  const mapped = extract.effectiveNeeds.map((need) => classify(need, mandate));
  const forbidden = mapped.filter((m) => m.reason === "forbidden");
  const approval = mapped.filter(
    (m) => m.reason === "gate" || m.reason === "unregistered" || m.reason === "unknown",
  );
  const allowed = mapped.filter((m) => m.reason === "allowed");

  let verdict: Verdict = "allow";
  if (forbidden.length) verdict = "reject";
  else if (approval.length) verdict = "needs-approval";

  const runtimeNotes = [
    "This preflight reads declared Blood services. It does not run the program.",
    "Budget, deadline, payment amounts, and argument values still need runtime enforcement.",
    "Blood's compiler decides whether undeclared host access is refused; this checker is an early filter, not a sandbox.",
  ];
  if (mandate.budget > 0) {
    runtimeNotes.push(
      `Mandate budget is ${mandate.budget}; a declared Payments/pay need does not prove the amount is inside that budget.`,
    );
  }
  if (mandate.deadline_s !== null) {
    runtimeNotes.push(
      `Mandate deadline is ${mandate.deadline_s}s from runtime start; the preflight cannot see wall-clock progress.`,
    );
  }
  if (extract.compiler && extract.compiler.available && extract.compiler.checked === false) {
    runtimeNotes.push("blood check did not pass; treat the program as unchecked Blood.");
  }

  const summary = summarise(verdict, mapped, mandate);
  const record: PreflightRecord = {
    kind: "blood-preflight",
    diffsheet: "0.2",
    verdict,
    needs: mapped.map((m) => m.capability),
    approval: approval.map((m) => m.capability),
    forbidden: forbidden.map((m) => `${m.capability} at ${m.file}:${m.line}`),
    budget: mandate.budget,
    deadline_s: mandate.deadline_s,
    note: "Preflight only. Not a Diffsheet move: nothing has been proposed or executed.",
  };

  return {
    verdict,
    summary,
    needs: unique(mapped.map((m) => m.service)),
    fails: extract.effectiveFails.map((f) => f.name),
    allowed,
    approval,
    forbidden,
    extract,
    mandate: {
      budget: mandate.budget,
      deadline_s: mandate.deadline_s,
      forbidden_verbs: mandate.forbidden_verbs,
      gate_verbs: mandate.gate_verbs,
    },
    record,
    runtimeNotes,
  };
}

function resolveMandate(input: Mandate | string | unknown): Mandate {
  if (typeof input === "string") return loadMandateFile(input);
  if (input && typeof input === "object" && "forbidden_verbs" in (input as object) && "bloodServices" in (input as object)) {
    return input as Mandate;
  }
  return parseMandate(input);
}

function classify(need: DeclaredName, mandate: Mandate): MappedNeed {
  const mapped = lookupService(need.name, mandate.bloodServices);
  const verb = mapped?.verb ?? kebab(need.name.split(".").pop() ?? need.name);
  const capability = mapped?.capability ?? need.name;
  const base = {
    service: need.name,
    verb,
    capability,
    file: need.file,
    line: need.line,
  };

  if (mandate.forbidden_verbs.includes(verb)) {
    return { ...base, reason: "forbidden" };
  }
  if (mandate.gate_verbs.includes(verb)) {
    return { ...base, reason: "gate" };
  }
  const spec = mandate.verbs?.[verb];
  if (spec) {
    if (mandate.gate_classes.includes(spec.cls)) {
      return { ...base, reason: "gate" };
    }
    return { ...base, reason: "allowed" };
  }
  if (!mapped) {
    return { ...base, reason: "unknown" };
  }
  return { ...base, reason: "unregistered" };
}

function summarise(verdict: Verdict, mapped: MappedNeed[], mandate: Mandate): string {
  const asked = unique(mapped.map((m) => m.capability));
  const askedText = asked.length ? joinAnd(asked) : "no host services";
  const forbiddenMandate = mandate.forbidden_verbs;
  const unusedForbidden = forbiddenMandate.filter(
    (verb) => !mapped.some((m) => m.verb === verb),
  );
  const unusedText = unusedForbidden.length
    ? `your mandate forbids ${joinAnd(unusedForbidden.map(prettyVerb))}, which it does not request`
    : forbiddenMandate.length
      ? `your mandate forbids ${joinAnd(forbiddenMandate.map(prettyVerb))}`
      : "your mandate lists no forbidden verbs";

  if (verdict === "reject") {
    const bad = mapped.filter((m) => m.reason === "forbidden");
    const where = bad
      .map((m) => `${m.capability} (${m.service} at ${m.file}:${m.line})`)
      .join("; ");
    return `This program asks for ${askedText}; ${unusedText}. Reject: forbidden ${where}.`;
  }
  if (verdict === "needs-approval") {
    const gates = unique(
      mapped
        .filter((m) => m.reason !== "allowed" && m.reason !== "forbidden")
        .map((m) => m.capability),
    );
    return `This program asks for ${askedText}; ${unusedText}: OK to run with approval for ${joinAnd(gates)}.`;
  }
  return `This program asks for ${askedText}; ${unusedText}: OK to run.`;
}

function prettyVerb(verb: string): string {
  if (verb === "send-email") return "Email";
  if (verb === "pay") return "Payments";
  return verb;
}

function joinAnd(items: string[]): string {
  if (items.length === 0) return "";
  if (items.length === 1) return items[0];
  if (items.length === 2) return `${items[0]} and ${items[1]}`;
  return `${items.slice(0, -1).join(", ")}, and ${items[items.length - 1]}`;
}

function unique(items: string[]): string[] {
  return [...new Set(items)];
}

export function formatCheck(result: CheckResult): string {
  const lines = [
    `verdict: ${result.verdict}`,
    result.summary,
    `needs: ${result.needs.join(", ") || "(none)"}`,
    `fails: ${result.fails.join(", ") || "(none)"}`,
  ];
  if (result.approval.length) {
    lines.push("needs approval:");
    for (const row of result.approval) {
      lines.push(`  ${row.capability}  ${row.service}  ${row.file}:${row.line}  (${row.reason})`);
    }
  }
  if (result.forbidden.length) {
    lines.push("forbidden:");
    for (const row of result.forbidden) {
      lines.push(`  ${row.capability}  ${row.service}  ${row.file}:${row.line}`);
    }
  }
  for (const note of result.runtimeNotes) lines.push(`note: ${note}`);
  return lines.join("\n");
}
