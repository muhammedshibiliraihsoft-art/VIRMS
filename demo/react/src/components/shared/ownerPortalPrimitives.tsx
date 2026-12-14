import React, { useState } from 'react';
import { ChevronDown } from 'lucide-react';

export function money(value: string | null | undefined): string {
  if (!value) return '—';
  const match = value.trim().match(/^(-?)(\d+)(?:\.(\d{1,2}))?$/);
  if (!match) return '—';
  const [, sign, whole, frac = '00'] = match;
  const grouped = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(BigInt(whole));
  return `${sign}₹${grouped}.${frac.padEnd(2, '0')}`;
}

export function moneyPaise(value: string | null | undefined): bigint {
  if (!value) return 0n;
  const match = value.trim().match(/^(-?)(\d+)(?:\.(\d{1,2}))?$/);
  if (!match) return 0n;
  const [, sign, whole, frac = ''] = match;
  const paise = BigInt(whole) * 100n + BigInt(frac.padEnd(2, '0'));
  return sign === '-' ? -paise : paise;
}

export function paiseToMoneyString(paise: bigint): string {
  const negative = paise < 0n;
  const abs = negative ? -paise : paise;
  return `${negative ? '-' : ''}${abs / 100n}.${String(abs % 100n).padStart(2, '0')}`;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? '—'
    : new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' }).format(parsed);
}

export type Tone = 'blue' | 'emerald' | 'amber' | 'rose' | 'indigo' | 'zinc';

const TONE_MAP: Record<Tone, { ring: string; badge: string; value: string }> = {
  blue: {
    ring: 'ring-1 ring-blue-500/15 dark:ring-blue-400/20',
    badge: 'bg-blue-500/12 text-blue-600 dark:bg-blue-500/20 dark:text-blue-300',
    value: 'text-blue-700 dark:text-blue-300',
  },
  emerald: {
    ring: 'ring-1 ring-emerald-500/15 dark:ring-emerald-400/20',
    badge: 'bg-emerald-500/12 text-emerald-600 dark:bg-emerald-500/20 dark:text-emerald-300',
    value: 'text-emerald-700 dark:text-emerald-300',
  },
  amber: {
    ring: 'ring-1 ring-amber-500/20 dark:ring-amber-400/20',
    badge: 'bg-amber-500/12 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300',
    value: 'text-amber-700 dark:text-amber-300',
  },
  rose: {
    ring: 'ring-1 ring-rose-500/20 dark:ring-rose-400/20',
    badge: 'bg-rose-500/12 text-rose-700 dark:bg-rose-500/20 dark:text-rose-300',
    value: 'text-rose-700 dark:text-rose-300',
  },
  indigo: {
    ring: 'ring-1 ring-indigo-500/15 dark:ring-indigo-400/20',
    badge: 'bg-indigo-500/12 text-indigo-600 dark:bg-indigo-500/20 dark:text-indigo-300',
    value: 'text-indigo-700 dark:text-indigo-300',
  },
  zinc: {
    ring: 'ring-1 ring-black/5 dark:ring-white/10',
    badge: 'bg-black/5 text-gray-600 dark:bg-white/10 dark:text-gray-300',
    value: 'text-gray-900 dark:text-white',
  },
};

export const KpiTile: React.FC<{
  label: string;
  value: string;
  subtext?: string;
  tone?: Tone;
  icon?: React.ReactNode;
}> = ({ label, value, subtext, tone = 'zinc', icon }) => {
  const styles = TONE_MAP[tone];
  return (
    <div className={`virms-glass-card min-w-0 rounded-2xl p-3 sm:p-3.5 flex flex-col justify-between gap-1.5 ${styles.ring}`}>
      <div className="flex items-center justify-between gap-2 min-w-0">
        <span className="truncate text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
          {label}
        </span>
        {icon && <span className={`shrink-0 rounded-lg p-1.5 ${styles.badge}`}>{icon}</span>}
      </div>
      <p className={`truncate text-base sm:text-lg font-extrabold tracking-tight tabular-nums ${styles.value}`}>
        {value}
      </p>
      {subtext && (
        <p className="truncate text-[10px] font-medium text-gray-500 dark:text-gray-400">
          {subtext}
        </p>
      )}
    </div>
  );
};

export const CollapsibleCard: React.FC<{
  title: string;
  summaryText?: string;
  count?: number | string;
  icon: React.ReactNode;
  defaultOpen?: boolean;
  onToggle?: (open: boolean) => void;
  children: React.ReactNode;
}> = ({ title, summaryText, count, icon, defaultOpen = false, onToggle, children }) => {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <section className="virms-glass-card rounded-2xl p-3.5 sm:p-4 overflow-hidden">
      <button
        type="button"
        onClick={() =>
          setOpen((prev) => {
            const next = !prev;
            onToggle?.(next);
            return next;
          })
        }
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2.5 text-left cursor-pointer min-w-0"
      >
        <div className="flex items-center gap-2.5 min-w-0 flex-1">
          <span className="shrink-0">{icon}</span>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 min-w-0">
              <span className="truncate text-sm font-extrabold text-gray-950 dark:text-white">
                {title}
              </span>
              {count !== undefined && (
                <span className="shrink-0 rounded-full bg-black/5 px-2 py-0.5 text-[10px] font-bold text-gray-700 dark:bg-white/10 dark:text-gray-200 tabular-nums">
                  {count}
                </span>
              )}
            </div>
            {summaryText && (
              <p className="truncate text-[11px] font-medium text-gray-500 dark:text-gray-400 mt-0.5">
                {summaryText}
              </p>
            )}
          </div>
        </div>
        <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-black/5 text-gray-600 dark:bg-white/10 dark:text-gray-300">
          <ChevronDown
            className={`h-4 w-4 transition-transform duration-200 ${open ? 'rotate-180' : ''}`}
          />
        </span>
      </button>

      {open && <div className="mt-3 pt-3 border-t border-black/5 dark:border-white/10">{children}</div>}
    </section>
  );
};

export const SectionHeader: React.FC<{
  title: string;
  subtitle?: string;
}> = ({ title, subtitle }) => (
  <div className="px-1 pt-1 flex items-baseline justify-between gap-2">
    <h2 className="text-[11px] font-extrabold uppercase tracking-widest text-gray-600 dark:text-gray-300">
      {title}
    </h2>
    {subtitle && (
      <span className="truncate text-[10px] font-medium text-gray-500 dark:text-gray-400">
        {subtitle}
      </span>
    )}
  </div>
);

export type AttentionAlert = {
  id: string;
  label: string;
  value?: string;
  tone: 'amber' | 'rose' | 'blue' | 'indigo' | 'emerald';
  onClick?: () => void;
};

const ALERT_TONE_CLASSES: Record<AttentionAlert['tone'], string> = {
  amber: 'bg-amber-500/12 text-amber-800 ring-amber-500/20 dark:bg-amber-500/20 dark:text-amber-200 dark:ring-amber-400/25',
  rose: 'bg-rose-500/12 text-rose-800 ring-rose-500/20 dark:bg-rose-500/20 dark:text-rose-200 dark:ring-rose-400/25',
  blue: 'bg-blue-500/12 text-blue-800 ring-blue-500/20 dark:bg-blue-500/20 dark:text-blue-200 dark:ring-blue-400/25',
  indigo: 'bg-indigo-500/12 text-indigo-800 ring-indigo-500/20 dark:bg-indigo-500/20 dark:text-indigo-200 dark:ring-indigo-400/25',
  emerald: 'bg-emerald-500/12 text-emerald-800 ring-emerald-500/20 dark:bg-emerald-500/20 dark:text-emerald-200 dark:ring-emerald-400/25',
};

export const AttentionRadar: React.FC<{
  title: string;
  calmMessage: string;
  alerts: AttentionAlert[];
}> = ({ title, calmMessage, alerts }) => (
  <section
    className="virms-glass-card rounded-2xl px-3.5 py-2.5 flex flex-wrap items-center gap-2"
    aria-label={title}
  >
    <span className="text-[10px] font-extrabold uppercase tracking-wider text-gray-500 dark:text-gray-400 shrink-0">
      {title}
    </span>
    {alerts.length === 0 ? (
      <span className="inline-flex items-center rounded-full bg-emerald-500/12 px-2.5 py-0.5 text-[11px] font-bold text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
        {calmMessage}
      </span>
    ) : (
      <div className="flex flex-wrap items-center gap-1.5 min-w-0">
        {alerts.map((alert) => {
          const cls = `inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-bold ring-1 ${ALERT_TONE_CLASSES[alert.tone]}`;
          if (alert.onClick) {
            return (
              <button
                key={alert.id}
                type="button"
                onClick={alert.onClick}
                className={`${cls} cursor-pointer hover:opacity-85 active:scale-95 transition`}
              >
                <span>{alert.label}</span>
                {alert.value && <strong className="tabular-nums">{alert.value}</strong>}
              </button>
            );
          }
          return (
            <span key={alert.id} className={cls}>
              <span>{alert.label}</span>
              {alert.value && <strong className="tabular-nums">{alert.value}</strong>}
            </span>
          );
        })}
      </div>
    )}
  </section>
);
