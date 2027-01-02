/**
 * Readable map from Blood services / package caps to Diffsheet mandate verbs.
 *
 * Classic already treats unlisted tools as needing a human. Unknown Blood
 * services follow that default. Names below are the Blood 0.0.30 host
 * services plus the purchase-demo services used in this package's examples.
 *
 * A mandate file may override or extend this table with `blood.services`.
 */

export interface ServiceMapEntry {
  verb: string;
  capability: string;
}

export const DEFAULT_SERVICE_MAP: Record<string, ServiceMapEntry> = {
  "std.sys.Fs": { verb: "file-system", capability: "File system" },
  "std.sys.Net": { verb: "network", capability: "Network" },
  "std.sys.Dns": { verb: "network", capability: "Network" },
  "std.sys.Unix": { verb: "network", capability: "Network" },
  "std.sys.Poll": { verb: "network", capability: "Network" },
  "std.sys.TlsRoots": { verb: "network", capability: "Network" },
  "std.sys.Clock": { verb: "clock", capability: "Clock" },
  "std.sys.Env": { verb: "env", capability: "Environment" },
  "std.sys.Stdio": { verb: "stdio", capability: "Stdio" },
  "std.sys.Tty": { verb: "tty", capability: "Terminal" },
  "std.sys.Process": { verb: "process", capability: "Process" },
  "std.sys.Random": { verb: "random", capability: "Random" },
  "std.sys.Signals": { verb: "signals", capability: "Signals" },
  "std.sys.Caps": { verb: "host-caps", capability: "Host caps" },
  "std.sys.HostTelemetry": { verb: "telemetry", capability: "Telemetry" },
  "std.sys.Threads": { verb: "scheduler", capability: "Scheduler" },
  "std.tasks.Tasks": { verb: "scheduler", capability: "Scheduler" },
  "std.Log": { verb: "log", capability: "Log" },
  "std.mem.Arena": { verb: "arena", capability: "Arena" },
  "std.Unsafe": { verb: "unsafe", capability: "Unsafe" },
  "std.os.Libc": { verb: "libc", capability: "Libc" },
  Db: { verb: "db", capability: "Database" },
  Quotes: { verb: "request-quote", capability: "Quotes" },
  Slot: { verb: "hold-slot", capability: "Slot hold" },
  Payments: { verb: "pay", capability: "Payments" },
  Email: { verb: "send-email", capability: "Email" },
  Mail: { verb: "send-email", capability: "Email" },
};

export function lookupService(
  service: string,
  overrides: Record<string, string>,
): ServiceMapEntry | null {
  if (overrides[service]) {
    const verb = overrides[service];
    return { verb, capability: labelFor(service, verb) };
  }
  if (DEFAULT_SERVICE_MAP[service]) return DEFAULT_SERVICE_MAP[service];
  const short = service.includes(".") ? service.slice(service.lastIndexOf(".") + 1) : service;
  if (overrides[short]) {
    const verb = overrides[short];
    return { verb, capability: labelFor(service, verb) };
  }
  if (DEFAULT_SERVICE_MAP[short]) return DEFAULT_SERVICE_MAP[short];
  return null;
}

function labelFor(service: string, verb: string): string {
  const known = DEFAULT_SERVICE_MAP[service] ?? DEFAULT_SERVICE_MAP[verb];
  if (known) return known.capability;
  return service;
}

export function kebab(name: string): string {
  return name
    .replace(/([a-z0-9])([A-Z])/g, "$1-$2")
    .replace(/[._]/g, "-")
    .replace(/-+/g, "-")
    .toLowerCase();
}
