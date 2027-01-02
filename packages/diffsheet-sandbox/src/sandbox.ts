/** Run model-written code in QuickJS compiled to WebAssembly.

QuickJS has no Node APIs, no filesystem, and no network. The only host
objects injected are the Diffsheet capability wrappers. Node's `vm` module
is not used: it is not a security boundary.

Limits, stated honestly in the README: this isolate stops the guest from
seeing host process/fs/net, but it is not a formally verified sandbox, a
WASM escape would be a host bug, and a determined guest can still burn CPU
until the interrupt deadline.
*/

import {
  newQuickJSWASMModule,
  type QuickJSContext,
  type QuickJSHandle,
} from "quickjs-emscripten";
import type { CapabilityFn } from "./capabilities.js";

export type SandboxOptions = {
  timeoutMs?: number;
  memoryBytes?: number;
  filename?: string;
};

export type SandboxResult = {
  ok: boolean;
  result?: unknown;
  error?: string;
  logs: string[];
};

function hostToVm(vm: QuickJSContext, value: unknown): QuickJSHandle {
  if (value === undefined) return vm.undefined;
  const json = JSON.stringify(value);
  if (json === undefined) return vm.undefined;
  const encoded = vm.newString(json);
  try {
    vm.setProp(vm.global, "__diffsheet_json", encoded);
    return vm.unwrapResult(vm.evalCode("JSON.parse(__diffsheet_json)"));
  } finally {
    encoded.dispose();
    vm.unwrapResult(vm.evalCode("delete globalThis.__diffsheet_json")).dispose();
  }
}

function injectCapabilities(
  vm: QuickJSContext,
  capabilities: Record<string, Record<string, CapabilityFn>>,
  bumpDeadline: () => void,
): void {
  for (const [ns, methods] of Object.entries(capabilities)) {
    const obj = vm.newObject();
    for (const [method, fn] of Object.entries(methods)) {
      const handle = vm.newFunction(method, (argHandle) => {
        const deferred = vm.newPromise();
        const args = argHandle ? vm.dump(argHandle) : {};
        Promise.resolve()
          .then(() => fn(args && typeof args === "object" ? args : {}))
          .then((result) => {
            bumpDeadline();
            const value = hostToVm(vm, result);
            deferred.resolve(value);
            value.dispose();
          })
          .catch((err: unknown) => {
            bumpDeadline();
            const message = err instanceof Error ? err.message : String(err);
            const name = err instanceof Error ? err.name : "Error";
            const error = vm.newError({ name, message });
            deferred.reject(error);
            error.dispose();
          })
          .finally(() => {
            deferred.settled.then(() => {
              vm.runtime.executePendingJobs();
              deferred.dispose();
            });
          });
        return deferred.handle;
      });
      vm.setProp(obj, method, handle);
      handle.dispose();
    }
    vm.setProp(vm.global, ns, obj);
    obj.dispose();
  }
}

async function resolveGuestPromise(
  vm: QuickJSContext,
  handle: QuickJSHandle,
): Promise<{ error?: QuickJSHandle; value?: QuickJSHandle }> {
  const pending = vm.resolvePromise(handle);
  const pump = () => {
    try {
      vm.runtime.executePendingJobs();
    } catch {
      // Context may already be disposed after a timeout.
    }
  };
  pump();
  const timer = setInterval(pump, 5);
  try {
    return await pending;
  } finally {
    clearInterval(timer);
    pump();
  }
}

function wrapSource(code: string): string {
  const trimmed = code.trim();
  return `(async () => {
    const __src = ${JSON.stringify(trimmed)};
    let __fn;
    try {
      __fn = (0, eval)("(" + __src + ")");
    } catch (err) {
      __fn = (0, eval)(__src);
    }
    if (typeof __fn === "function") return await __fn();
    return __fn;
  })()`;
}

export async function runInSandbox(
  code: string,
  capabilities: Record<string, Record<string, CapabilityFn>>,
  options: SandboxOptions = {},
): Promise<SandboxResult> {
  const timeoutMs = options.timeoutMs ?? 30_000;
  const memoryBytes = options.memoryBytes ?? 32 * 1024 * 1024;
  const logs: string[] = [];
  const module = await newQuickJSWASMModule();
  const vm = module.newContext();
  vm.runtime.setMemoryLimit(memoryBytes);
  // Deadline is reset around host waits so a human approval pause does not
  // count as guest CPU time. The interrupt still stops runaway guest loops.
  let deadline = Date.now() + timeoutMs;
  vm.runtime.setInterruptHandler(() => Date.now() > deadline);
  const bumpDeadline = () => {
    deadline = Date.now() + timeoutMs;
  };
  try {
    const consoleObj = vm.newObject();
    const logFn = vm.newFunction("log", (...args) => {
      logs.push(args.map((h) => String(vm.dump(h))).join(" "));
    });
    vm.setProp(consoleObj, "log", logFn);
    vm.setProp(vm.global, "console", consoleObj);
    logFn.dispose();
    consoleObj.dispose();

    injectCapabilities(vm, capabilities, bumpDeadline);

    const evaluated = vm.evalCode(wrapSource(code), options.filename ?? "agent.js");
    if (evaluated.error) {
      const dumped = vm.dump(evaluated.error);
      evaluated.error.dispose();
      return { ok: false, error: formatDump(dumped), logs };
    }
    const promiseHandle = evaluated.value;
    const resolved = await resolveGuestPromise(vm, promiseHandle);
    promiseHandle.dispose();
    if (resolved.error) {
      const dumped = vm.dump(resolved.error);
      resolved.error.dispose();
      return { ok: false, error: formatDump(dumped), logs };
    }
    if (!resolved.value) {
      return { ok: false, error: "sandbox returned no value", logs };
    }
    const result = vm.dump(resolved.value);
    resolved.value.dispose();
    return { ok: true, result, logs };
  } finally {
    vm.dispose();
  }
}

function formatDump(dumped: unknown): string {
  if (dumped && typeof dumped === "object" && "message" in dumped) {
    const obj = dumped as { name?: string; message?: string };
    return `${obj.name || "Error"}: ${obj.message || String(dumped)}`;
  }
  return String(dumped);
}

export async function probeSandboxIsolation(): Promise<Record<string, string>> {
  const module = await newQuickJSWASMModule();
  const vm = module.newContext();
  try {
    const names = ["process", "require", "fetch", "Buffer", "Deno"];
    const out: Record<string, string> = {};
    for (const name of names) {
      const result = vm.evalCode(`typeof ${name}`);
      if (result.error) {
        out[name] = "error";
        result.error.dispose();
      } else {
        out[name] = String(vm.dump(result.value));
        result.value.dispose();
      }
    }
    return out;
  } finally {
    vm.dispose();
  }
}
