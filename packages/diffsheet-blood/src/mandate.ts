import { readFileSync } from "node:fs";

import type { Mandate, VerbSpec } from "./types.js";

const IDENT = /^[a-z][a-z0-9_-]*$/;

export function loadMandateFile(path: string): Mandate {
  const raw = JSON.parse(readFileSync(path, "utf8")) as unknown;
  return parseMandate(raw);
}

export function parseMandate(raw: unknown): Mandate {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("mandate must be a JSON object");
  }
  const root = raw as Record<string, unknown>;
  const mandateRaw =
    root.mandate && typeof root.mandate === "object" && !Array.isArray(root.mandate)
      ? (root.mandate as Record<string, unknown>)
      : root.budget !== undefined || root.forbidden_verbs !== undefined || root.verbs !== undefined
        ? root
        : null;
  if (!mandateRaw) {
    throw new Error("JSON must be a Classic config with a mandate object, or a mandate object");
  }

  const bloodBlock =
    (root.blood && typeof root.blood === "object" && !Array.isArray(root.blood)
      ? (root.blood as Record<string, unknown>)
      : null) ??
    (mandateRaw.blood && typeof mandateRaw.blood === "object"
      ? (mandateRaw.blood as Record<string, unknown>)
      : null);

  const bloodServices: Record<string, string> = {};
  const servicesRaw = bloodBlock?.services;
  if (servicesRaw && typeof servicesRaw === "object" && !Array.isArray(servicesRaw)) {
    for (const [k, v] of Object.entries(servicesRaw as Record<string, unknown>)) {
      if (typeof v !== "string" || !IDENT.test(v)) {
        throw new Error(`blood.services.${k} must be a notation ident`);
      }
      bloodServices[k] = v;
    }
  }

  return {
    budget: numberOr(mandateRaw.budget, 0, "budget"),
    deadline_s:
      mandateRaw.deadline_s === undefined || mandateRaw.deadline_s === null
        ? null
        : numberOr(mandateRaw.deadline_s, 0, "deadline_s"),
    forbidden_verbs: identList(mandateRaw.forbidden_verbs, "forbidden_verbs"),
    gate_verbs: identList(mandateRaw.gate_verbs, "gate_verbs"),
    gate_classes: classList(mandateRaw.gate_classes),
    verbs: parseVerbs(mandateRaw.verbs),
    outcome: typeof root.outcome === "string" ? root.outcome : null,
    bloodServices,
  };
}

function numberOr(value: unknown, fallback: number, name: string): number {
  if (value === undefined || value === null) return fallback;
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
    throw new Error(`${name} must be a finite number >= 0`);
  }
  return value;
}

function identList(value: unknown, name: string): string[] {
  if (value === undefined || value === null) return [];
  if (!Array.isArray(value)) throw new Error(`${name} must be a list of idents`);
  return value.map((item) => {
    if (typeof item !== "string" || !IDENT.test(item)) {
      throw new Error(`${name} entry must be a notation ident, got ${JSON.stringify(item)}`);
    }
    return item;
  });
}

function classList(value: unknown): number[] {
  if (value === undefined || value === null) return [2, 3];
  if (!Array.isArray(value)) throw new Error("gate_classes must be a list");
  return value.map((cls) => {
    if (cls !== 0 && cls !== 1 && cls !== 2 && cls !== 3) {
      throw new Error(`gate class must be c0-c3, got ${JSON.stringify(cls)}`);
    }
    return cls;
  });
}

function parseVerbs(raw: unknown): Record<string, VerbSpec> | null {
  if (raw === undefined || raw === null) return null;
  if (typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("mandate.verbs must be an object");
  }
  const out: Record<string, VerbSpec> = {};
  for (const [verb, spec] of Object.entries(raw as Record<string, unknown>)) {
    if (!IDENT.test(verb)) throw new Error(`registry verb must be a notation ident, got ${verb}`);
    if (typeof spec === "number") {
      out[verb] = { cls: spec, effects: [] };
    } else if (spec && typeof spec === "object" && !Array.isArray(spec)) {
      const obj = spec as Record<string, unknown>;
      if (typeof obj.cls !== "number") throw new Error(`verb ${verb} needs cls`);
      const effects = Array.isArray(obj.effects)
        ? obj.effects.map((e) => {
            if (typeof e !== "string" || !IDENT.test(e)) {
              throw new Error(`verb ${verb} effect must be a notation ident`);
            }
            return e;
          })
        : [];
      out[verb] = { cls: obj.cls, effects };
    } else {
      throw new Error(`verb ${verb} must be an int or object`);
    }
  }
  return out;
}
