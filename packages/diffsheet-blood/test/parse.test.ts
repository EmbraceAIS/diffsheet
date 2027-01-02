import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { parseItems, parsePackageCaps, tokenize } from "../src/parse.js";

describe("tokenize", () => {
  it("skips line comments and keeps needs rows", () => {
    const tokens = tokenize('fn f() needs { std.sys.Fs } { /* no */ }\n// needs { Email }\n');
    const values = tokens.map((t) => t.value);
    assert.ok(values.includes("needs"));
    assert.ok(values.includes("std"));
    assert.equal(values.includes("Email"), false);
  });

  it("records line numbers", () => {
    const tokens = tokenize("fn a() {\n}\nfn b() needs { Net } {\n}\n");
    const needs = tokens.find((t) => t.value === "needs");
    assert.equal(needs?.line, 3);
  });
});

describe("parseItems", () => {
  it("reads needs and fails after the return type", () => {
    const items = parseItems(`
pub fn write_line(path: str, line: str) -> () needs { std.sys.Fs } fails { std.sys.IoError } {
    std.sys.Fs.write_all(path, line)?
}
`);
    assert.equal(items.length, 1);
    assert.equal(items[0].name, "write_line");
    assert.deepEqual(items[0].needs.map((n) => n.name), ["std.sys.Fs"]);
    assert.deepEqual(items[0].fails.map((n) => n.name), ["std.sys.IoError"]);
  });

  it("reads private helpers that blood map --sig omits", () => {
    const items = parseItems(`
priv fn secret() needs { std.sys.Fs } {
}
`);
    assert.equal(items[0].visibility, "priv");
    assert.equal(items[0].needs[0].name, "std.sys.Fs");
  });

  it("reads multiline needs paths", () => {
    const items = parseItems("fn f() needs { std.sys\n.Clock } {}\n");
    assert.deepEqual(items[0].needs.map((n) => n.name), ["std.sys.Clock"]);
  });

  it("reads layer needs", () => {
    const items = parseItems(
      "layer ConfigFile(path: str): Config needs { Fs } fails { IoError } {\n    fn read() -> u64 { 1 }\n}\n",
    );
    assert.equal(items[0].kind, "layer");
    assert.deepEqual(items[0].needs.map((n) => n.name), ["Fs"]);
    assert.deepEqual(items[0].fails.map((n) => n.name), ["IoError"]);
  });

  it("does not treat needs inside a string as a declaration", () => {
    const items = parseItems('fn f() { let s = "needs { Email }" }\n');
    assert.equal(items[0].needs.length, 0);
  });
});

describe("parsePackageCaps", () => {
  it("reads package.blood caps", () => {
    const caps = parsePackageCaps(`Package {
    name: "app"
    caps: [.Fs, .Net, .Clock]
}`);
    assert.deepEqual(caps, ["Fs", "Net", "Clock"]);
  });
});
