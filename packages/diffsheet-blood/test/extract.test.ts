import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { extractFiles, extractFromSources } from "../src/extract.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "examples");

describe("extract", () => {
  it("unions helper needs into the program even when main omits them", () => {
    const extract = extractFromSources(
      [
        {
          file: "main.blood",
          source: `
namespace purchase
pub fn pay_deposit(amount: u64) -> bool needs { Payments } { true }
pub fn main() -> u8 needs { std.sys.Stdio } {
    let _ = pay_deposit(1)
    0
}
`,
        },
      ],
      { useCompiler: false },
    );
    const names = extract.effectiveNeeds.map((n) => n.name);
    assert.ok(names.includes("Payments"));
    assert.ok(names.includes("std.sys.Stdio"));
    assert.equal(extract.entry?.name, "main");
  });

  it("expands std.sys.Host to the Blood 0.0.30 bundle", () => {
    const extract = extractFromSources(
      [
        {
          file: "main.blood",
          source: "pub fn main() needs { std.sys.Host } { }\n",
        },
      ],
      { useCompiler: false },
    );
    const names = extract.effectiveNeeds.map((n) => n.name);
    assert.ok(names.includes("std.sys.Fs"));
    assert.ok(names.includes("std.sys.Net"));
    assert.ok(names.includes("std.sys.Clock"));
    assert.equal(names.includes("std.sys.Host"), false);
  });

  it("follows a local call transitively", () => {
    const extract = extractFromSources(
      [
        {
          file: "a.blood",
          source: `
fn inner() needs { Email } { }
fn outer() { inner() }
fn main() { outer() }
`,
        },
      ],
      { useCompiler: false },
    );
    const main = extract.items.find((i) => i.name === "main");
    assert.ok(main?.needs.some((n) => n.name === "Email"));
  });

  it("reads the purchase-allowed example", () => {
    const extract = extractFiles([join(root, "purchase-allowed")], { useCompiler: false });
    const names = extract.effectiveNeeds.map((n) => n.name);
    assert.ok(names.includes("Quotes"));
    assert.ok(names.includes("Slot"));
    assert.ok(names.includes("std.sys.Net"));
    assert.equal(names.includes("Payments"), false);
    assert.equal(names.includes("Email"), false);
  });
});
