/** Host-side helpers for wrapping Code Mode connector tools with Diffsheet.

This module does not import `@cloudflare/codemode`. The Cloudflare runtime
needs Durable Objects and a Dynamic Worker Loader, which this offline demo
does not have. See README for the integration sketch and what was verified.
*/

import type { CapabilityFn } from "./capabilities.js";
import { CapabilityHost } from "./capabilities.js";

export type CodemodeTool = {
  description?: string;
  execute: (args: Record<string, unknown>) => unknown | Promise<unknown>;
  requiresApproval?: boolean;
};

/** Wrap connector tools so every call still goes through Diffsheet.

Diffsheet gates block inside `execute` until a human decides. Do not also
set Code Mode `requiresApproval` for those tools: Code Mode approvals abort
the pass and replay the script, while Diffsheet keeps the script paused on
`await`.
*/
export function wrapCodemodeTools(
  host: CapabilityHost,
  namespace: string,
  tools: Record<string, CodemodeTool>,
): Record<string, CodemodeTool> {
  const wrapped: Record<string, CodemodeTool> = {};
  for (const [name, tool] of Object.entries(tools)) {
    const path = `${namespace}.${name}`;
    wrapped[name] = {
      ...tool,
      requiresApproval: false,
      execute: async (args) => host.invoke(path, args),
    };
  }
  return wrapped;
}

export function capabilitiesFromHost(host: CapabilityHost): Record<string, Record<string, CapabilityFn>> {
  return host.wrap();
}
