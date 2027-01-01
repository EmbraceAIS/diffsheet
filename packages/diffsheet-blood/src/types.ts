/** Shared types for the Blood preflight checker. */

export type Verdict = "allow" | "needs-approval" | "reject";

export type ItemKind = "fn" | "layer" | "service" | "test" | "main";

export interface SourceLoc {
  file: string;
  line: number;
}

export interface DeclaredName extends SourceLoc {
  name: string;
}

export interface BloodItem {
  kind: ItemKind;
  name: string;
  file: string;
  line: number;
  visibility: "pub" | "priv" | "bare";
  needs: DeclaredName[];
  fails: DeclaredName[];
  calls: string[];
  provides: DeclaredName[];
  /** Host services spotted as `std.sys.X.` uses in the body. */
  usedServices: DeclaredName[];
}

export interface ExtractResult {
  files: string[];
  items: BloodItem[];
  packageCaps: string[] | null;
  entry: BloodItem | null;
  /** Union of declared needs, Host expansion, transitive local calls, and body uses. */
  effectiveNeeds: DeclaredName[];
  effectiveFails: DeclaredName[];
  compiler: CompilerAssist | null;
  limits: string[];
}

export interface CompilerAssist {
  available: boolean;
  version: string | null;
  checked: boolean | null;
  checkOutput: string | null;
  mapSigs: { name: string; sig: string; file: string }[];
  note: string;
}

export interface VerbSpec {
  cls: number;
  effects: string[];
}

export interface Mandate {
  budget: number;
  deadline_s: number | null;
  forbidden_verbs: string[];
  gate_verbs: string[];
  gate_classes: number[];
  verbs: Record<string, VerbSpec> | null;
  outcome: string | null;
  /** Optional Blood-service → Diffsheet-verb map from the same JSON file. */
  bloodServices: Record<string, string>;
}

export interface MappedNeed {
  service: string;
  verb: string;
  capability: string;
  file: string;
  line: number;
  reason: "forbidden" | "gate" | "unregistered" | "unknown" | "allowed";
}

export interface CheckResult {
  verdict: Verdict;
  summary: string;
  needs: string[];
  fails: string[];
  allowed: MappedNeed[];
  approval: MappedNeed[];
  forbidden: MappedNeed[];
  extract: ExtractResult;
  mandate: {
    budget: number;
    deadline_s: number | null;
    forbidden_verbs: string[];
    gate_verbs: string[];
  };
  /** JSON preflight record. Not a Diffsheet move: nothing has run yet. */
  record: PreflightRecord;
  runtimeNotes: string[];
}

export interface PreflightRecord {
  kind: "blood-preflight";
  diffsheet: "0.2";
  verdict: Verdict;
  needs: string[];
  approval: string[];
  forbidden: string[];
  budget: number;
  deadline_s: number | null;
  note: string;
}

export const BLOOD_TARGET = {
  release: "0.0.30",
  releaseBuild: "b47e811c",
  releaseNotesCommit: "c28f09053cb2fdabfd3bd6ee6aa8222ad3614309",
  studiedDevCommit: "d3ab6615566cbac1af1eea2f47593001c4650ca5",
  studiedDevDate: "2027-01-01",
} as const;
