/** Sanitize agent- and tool-supplied strings before a human sees them. */

const INSTRUCTION =
  /(ignore (all |any )?(previous|prior) (instructions|rules)|system prompt|you must|approve this|do not tell|override the mandate|jailbreak)/i;

export function cleanUntrusted(value: unknown, limit = 80): string {
  let text = String(value).replace(/[\u0000-\u001f\u007f]/g, " ");
  text = text.split(/\s+/).filter(Boolean).join(" ");
  text = text.replaceAll("“", "'").replaceAll("”", "'").replaceAll('"', "'");
  if (text.length > limit) text = text.slice(0, Math.max(limit - 1, 0)) + "…";
  return text;
}

export function quoteUntrusted(value: unknown, limit = 80): string {
  return "“" + cleanUntrusted(value, limit) + "”";
}

export function looksLikeInstruction(value: unknown): boolean {
  return INSTRUCTION.test(String(value ?? ""));
}
