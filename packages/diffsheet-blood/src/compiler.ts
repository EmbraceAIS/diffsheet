import { spawnSync } from "node:child_process";

import type { CompilerAssist } from "./types.js";

export function bloodOnPath(): string | null {
  const probe = spawnSync("blood", ["--version"], { encoding: "utf8" });
  if (probe.status === 0) return (probe.stdout || probe.stderr).trim();
  return null;
}

export function tryCompilerAssist(packageDir: string): CompilerAssist {
  const version = bloodOnPath();
  if (!version) {
    return {
      available: false,
      version: null,
      checked: null,
      checkOutput: null,
      mapSigs: [],
      note: "Blood toolchain not on PATH; parser-only extraction.",
    };
  }

  const check = spawnSync("blood", ["check"], {
    cwd: packageDir,
    encoding: "utf8",
    timeout: 60_000,
  });
  const map = spawnSync("blood", ["map", "--sig", "--format=json"], {
    cwd: packageDir,
    encoding: "utf8",
    timeout: 60_000,
  });

  let mapSigs: CompilerAssist["mapSigs"] = [];
  if (map.status === 0 && map.stdout) {
    try {
      const parsed = JSON.parse(map.stdout) as {
        sigs?: { name: string; sig: string; file: string }[];
      };
      mapSigs = parsed.sigs ?? [];
    } catch {
      mapSigs = [];
    }
  }

  const checked = check.status === 0;
  return {
    available: true,
    version,
    checked,
    checkOutput: ((check.stdout || "") + (check.stderr || "")).trim() || null,
    mapSigs,
    note: checked
      ? "blood check passed; public needs/fails were also read from blood map --sig."
      : "blood check did not pass; mandate verdict still uses declared needs from the parser.",
  };
}
