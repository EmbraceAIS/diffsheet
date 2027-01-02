import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { formatG } from "../src/format.js";
import { parse, validate } from "../src/notation.js";

const here = dirname(fileURLToPath(import.meta.url));
const pkgRoot = join(here, "..", "..");
const repoRoot = join(pkgRoot, "..", "..");

test("formatG matches Python :g for Diffsheet numbers", () => {
  const values = [0, 500, 1000, 21000, 46000, 50000, 1.5, 9.5, 18.5, 33.333333333, 92, 1e-5];
  const py = spawnSync(
    "python3",
    ["-c", "import json,sys; vals=json.load(sys.stdin); print(json.dumps([format(float(v),'g') for v in vals]))"],
    { input: JSON.stringify(values), encoding: "utf8" },
  );
  assert.equal(py.status, 0, py.stderr);
  const expected = JSON.parse(py.stdout);
  assert.deepEqual(values.map((v) => formatG(v)), expected);
});

test("Python and TypeScript scores match on shared fixtures", () => {
  const run = spawnSync("node", [join(pkgRoot, "dist", "scripts", "run-conformance.js")], {
    encoding: "utf8",
    cwd: pkgRoot,
  });
  assert.equal(run.status, 0, run.stdout + run.stderr);
  assert.match(run.stdout, /OK  purchase-approval-record/);
});

test("example dsheet files parse and validate", () => {
  for (const name of ["transactional.dsheet", "monitoring.dsheet", "salami.dsheet", "gate-blunder.dsheet"]) {
    const text = readFileSync(join(repoRoot, "examples", name), "utf8");
    const score = parse(text);
    const report = validate(score);
    assert.ok(Number(report.moves) > 0, name);
  }
});
