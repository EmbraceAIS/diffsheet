#!/usr/bin/env node
import { checkBlood, formatCheck } from "./check.js";
import { extractFiles } from "./extract.js";
import { BLOOD_TARGET } from "./types.js";

function usage(): string {
  return `diffsheet-blood — experimental Blood preflight against a Diffsheet mandate

Usage:
  diffsheet-blood check <files-or-dirs...> --mandate <file> [--json] [--no-compiler]
  diffsheet-blood extract <files-or-dirs...> [--json] [--no-compiler]
  diffsheet-blood version

Exit codes for check: 0 allow, 2 needs-approval, 1 reject, 3 usage/IO error.

Blood decides what code may touch. Diffsheet decides how much, by when,
with whose approval, and records what happened. This command is an early
filter, not a security boundary.

Targeted Blood: ${BLOOD_TARGET.release} (studied dev ${BLOOD_TARGET.studiedDevCommit.slice(0, 12)}).
`;
}

export function main(argv: string[] = process.argv.slice(2)): number {
  if (argv.length === 0 || argv[0] === "-h" || argv[0] === "--help") {
    process.stdout.write(usage());
    return argv.length === 0 ? 3 : 0;
  }
  const cmd = argv[0];
  if (cmd === "version") {
    process.stdout.write(
      `diffsheet-blood 0.0.1 (Blood ${BLOOD_TARGET.release}, dev ${BLOOD_TARGET.studiedDevCommit})\n`,
    );
    return 0;
  }

  const json = argv.includes("--json");
  const useCompiler = !argv.includes("--no-compiler");
  const mandateIdx = argv.indexOf("--mandate");
  const mandatePath = mandateIdx >= 0 ? argv[mandateIdx + 1] : undefined;
  const files = argv.slice(1).filter((a, i) => {
    const abs = i + 1;
    if (a.startsWith("--")) return false;
    if (mandateIdx >= 0 && abs === mandateIdx + 1) return false;
    return true;
  });

  try {
    if (cmd === "extract") {
      if (!files.length) {
        process.stderr.write(usage());
        return 3;
      }
      const extract = extractFiles(files, { useCompiler });
      if (json) process.stdout.write(JSON.stringify(extract, null, 2) + "\n");
      else {
        for (const item of extract.items) {
          const needs = item.needs.map((n) => n.name).join(", ") || "-";
          const fails = item.fails.map((n) => n.name).join(", ") || "-";
          process.stdout.write(
            `${item.file}:${item.line} ${item.kind} ${item.name} needs { ${needs} } fails { ${fails} }\n`,
          );
        }
        process.stdout.write(
          `effective needs: ${extract.effectiveNeeds.map((n) => n.name).join(", ") || "(none)"}\n`,
        );
      }
      return 0;
    }

    if (cmd === "check") {
      if (!files.length || !mandatePath) {
        process.stderr.write(usage());
        return 3;
      }
      const result = checkBlood({ files, mandate: mandatePath, useCompiler });
      if (json) process.stdout.write(JSON.stringify(result, null, 2) + "\n");
      else process.stdout.write(formatCheck(result) + "\n");
      if (result.verdict === "allow") return 0;
      if (result.verdict === "needs-approval") return 2;
      return 1;
    }

    process.stderr.write(usage());
    return 3;
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    process.stderr.write(`diffsheet-blood: ${message}\n`);
    return 3;
  }
}

const isDirect = process.argv[1] && /cli\.(js|ts)$/.test(process.argv[1]);
if (isDirect) {
  process.exit(main());
}
