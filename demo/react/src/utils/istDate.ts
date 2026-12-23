const IST_TIMEZONE = 'Asia/Kolkata';

const IST_DATE_FORMATTER = new Intl.DateTimeFormat('en-CA', {
  timeZone: IST_TIMEZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
});

const IST_DATETIME_FORMATTER = new Intl.DateTimeFormat('en-CA', {
  timeZone: IST_TIMEZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});

function toValidDate(input?: string | Date | number): Date | null {
  if (input === undefined || input === null || input === '') return new Date();
  const parsed = input instanceof Date ? input : new Date(input);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/** Returns YYYY-MM-DD in Asia/Kolkata regardless of browser timezone. */
export function istDateString(input?: string | Date | number): string {
  const date = toValidDate(input);
  if (!date) return '';
  return IST_DATE_FORMATTER.format(date);
}

/** Returns YYYY-MM-DDTHH:mm in Asia/Kolkata for datetime-local inputs. */
export function istDateTimeLocal(input?: string | Date | number): string {
  const date = toValidDate(input);
  if (!date) return '';
  const parts = IST_DATETIME_FORMATTER.formatToParts(date);
  const byType: Record<string, string> = {};
  for (const part of parts) {
    byType[part.type] = part.value;
  }
  const hour = byType.hour === '24' ? '00' : (byType.hour ?? '00');
  return `${byType.year}-${byType.month}-${byType.day}T${hour}:${byType.minute ?? '00'}`;
}

/** Converts a naive YYYY-MM-DDTHH:mm input (interpreted in IST +05:30) or ISO timestamp to UTC ISO-8601. */
export function istLocalToIso(value?: string): string {
  const trimmed = value?.trim() ?? '';
  if (!trimmed) return new Date().toISOString();
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(trimmed)) {
    const withSeconds = trimmed.length === 16 ? `${trimmed}:00` : trimmed;
    const parsed = new Date(`${withSeconds}+05:30`);
    if (!Number.isNaN(parsed.getTime())) return parsed.toISOString();
  }
  const fallback = new Date(trimmed);
  return Number.isNaN(fallback.getTime()) ? new Date().toISOString() : fallback.toISOString();
}

export function isFutureIstDateTime(value?: string): boolean {
  const trimmed = value?.trim() ?? '';
  if (!trimmed) return false;
  const iso = istLocalToIso(trimmed);
  const parsed = Date.parse(iso);
  return !Number.isNaN(parsed) && parsed > Date.now();
}

/** Shifts a YYYY-MM-DD calendar date by deltaDays without timezone drift. */
export function shiftIstDate(dateStr: string, deltaDays: number): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec((dateStr || '').trim());
  const base = match
    ? new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])))
    : (() => {
        const today = istDateString();
        const t = /^(\d{4})-(\d{2})-(\d{2})$/.exec(today);
        return t ? new Date(Date.UTC(Number(t[1]), Number(t[2]) - 1, Number(t[3]))) : new Date();
      })();
  base.setUTCDate(base.getUTCDate() + deltaDays);
  const y = base.getUTCFullYear();
  const m = String(base.getUTCMonth() + 1).padStart(2, '0');
  const d = String(base.getUTCDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

/** Shifts the date portion of a YYYY-MM-DDTHH:mm value by deltaDays while keeping the time. */
export function shiftIstDateTimeLocal(value: string, deltaDays: number): string {
  const trimmed = (value || '').trim();
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(trimmed);
  if (!match) return istDateTimeLocal();
  return `${shiftIstDate(match[1], deltaDays)}T${match[2]}`;
}
