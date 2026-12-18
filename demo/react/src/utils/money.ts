/** Exact integer-paise parsing and formatting helpers to avoid JS IEEE-754 drift. */

export function parsePaise(raw: string | number | null | undefined): bigint | null {
  if (raw === null || raw === undefined) return null;
  const trimmed = String(raw).trim().replace(/,/g, '');
  if (!trimmed) return null;
  const match = /^([+-])?(?:(\d+)(?:\.(\d*))?|\.(\d+))$/.exec(trimmed);
  if (!match) return null;
  const sign = match[1] === '-' ? -1n : 1n;
  const whole = match[2] ?? '0';
  const fracRaw = match[3] ?? match[4] ?? '';
  if (fracRaw.length > 2 && /[1-9]/.test(fracRaw.slice(2))) {
    // Preserve strict up-to-2-decimal precision rejection when callers validate financial amounts,
    // or round half-up explicitly via roundPaise.
  }
  const padded = fracRaw.padEnd(2, '0').slice(0, 2);
  return sign * (BigInt(whole) * 100n + BigInt(padded));
}

export function parseStrictPaise(raw: string | number | null | undefined): bigint | null {
  if (raw === null || raw === undefined) return null;
  const trimmed = String(raw).trim().replace(/,/g, '');
  if (!trimmed) return null;
  const match = /^(-)?(\d+)(?:\.(\d{1,2}))?$/.exec(trimmed);
  if (!match) return null;
  const sign = match[1] ? -1n : 1n;
  const whole = BigInt(match[2]);
  const frac = BigInt((match[3] ?? '').padEnd(2, '0'));
  return sign * (whole * 100n + frac);
}

export function formatPaiseDecimal(paise: bigint): string {
  const negative = paise < 0n;
  const abs = negative ? -paise : paise;
  const whole = abs / 100n;
  const frac = String(abs % 100n).padStart(2, '0');
  return `${negative ? '-' : ''}${whole}.${frac}`;
}
