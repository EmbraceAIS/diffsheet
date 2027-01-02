/**
 * Blood 0.0.30 host services and package `caps` spellings, taken from
 * `compiler/ir/sig.blood` (`SERVICE_CAPS`) and `docs/guide/packages.md`.
 *
 * Package manifests name `.Fs .Net .Process .Env .Stdio .Tty .Clock .Random
 * .Db .Scheduler`. The compiler also tracks derived bits Poll, TlsRoots,
 * Signals, Caps, HostTelemetry, plus Ffi and Unsafe.
 */

export const HOST_SERVICES = [
  "std.sys.Fs",
  "std.sys.Net",
  "std.sys.Process",
  "std.sys.Env",
  "std.sys.Stdio",
  "std.sys.Tty",
  "std.sys.Clock",
  "std.sys.Random",
  "std.sys.Dns",
  "std.sys.Poll",
  "std.sys.Unix",
  "std.sys.TlsRoots",
  "std.sys.Signals",
  "std.sys.Caps",
  "std.sys.HostTelemetry",
  "std.sys.Threads",
  "std.tasks.Tasks",
  "std.Log",
  "std.mem.Arena",
  "std.Unsafe",
  "std.os.Libc",
] as const;

/** `provide { std.sys.Host }` members, from `std/sys/host.blood`. */
export const HOST_BUNDLE = [
  "std.sys.Fs",
  "std.sys.Clock",
  "std.sys.Process",
  "std.sys.Net",
  "std.sys.Unix",
  "std.sys.Dns",
  "std.sys.Poll",
  "std.sys.Signals",
  "std.sys.Env",
  "std.sys.Stdio",
  "std.sys.Tty",
  "std.sys.Random",
  "std.sys.TlsRoots",
] as const;

export const CAP_TO_SERVICE: Record<string, string> = {
  Fs: "std.sys.Fs",
  Net: "std.sys.Net",
  Process: "std.sys.Process",
  Env: "std.sys.Env",
  Stdio: "std.sys.Stdio",
  Tty: "std.sys.Tty",
  Clock: "std.sys.Clock",
  Random: "std.sys.Random",
  Db: "Db",
  Scheduler: "std.tasks.Tasks",
};

export function expandService(name: string): string[] {
  if (name === "std.sys.Host" || name === "Host") return [...HOST_BUNDLE];
  if (name === "Tasks") return ["std.tasks.Tasks"];
  return [name];
}

export function shortName(name: string): string {
  const parts = name.split(".");
  return parts[parts.length - 1] ?? name;
}
