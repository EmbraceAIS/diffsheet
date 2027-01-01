/** Match Python's default ``format(value, "g")`` / ``"+g"`` for Diffsheet fields.

Python uses 6 significant digits, strips trailing zeros, and switches to
scientific notation when the exponent is < -4 or >= precision. Diffsheet
scores hash the canonical text, so TypeScript must emit the same characters.
*/

export function formatG(value: number, plus = false): string {
  if (!Number.isFinite(value)) {
    throw new Error(`cannot format non-finite number ${value}`);
  }
  if (Object.is(value, -0) || value === 0) {
    return plus ? "+0" : "0";
  }
  const sign = value < 0 ? "-" : plus ? "+" : "";
  const abs = Math.abs(value);
  const precision = 6;
  const exp = Math.floor(Math.log10(abs));
  let body: string;
  if (exp < -4 || exp >= precision) {
    body = trimScientific(abs.toExponential(precision - 1));
  } else {
    const digitsAfter = Math.max(precision - exp - 1, 0);
    body = trimFixed(abs.toFixed(digitsAfter));
  }
  return sign + body;
}

function trimFixed(text: string): string {
  if (!text.includes(".")) return text;
  return text.replace(/\.?0+$/, "");
}

function trimScientific(text: string): string {
  const match = text.match(/^(\d+)(?:\.(\d+))?e([+-])(\d+)$/i);
  if (!match) return text;
  const whole = match[1];
  const frac = (match[2] || "").replace(/0+$/, "");
  const expSign = match[3];
  const expDigits = match[4].padStart(2, "0");
  const mantissa = frac ? `${whole}.${frac}` : whole;
  return `${mantissa}e${expSign}${expDigits}`;
}
