import type { ReportColumn } from '../../api/reportsApi';

export type ReportColorKey =
  | 'income'
  | 'expense'
  | 'credit'
  | 'purchase'
  | 'adjustment'
  | 'running_capital';

export interface ReportColorToken {
  key: ReportColorKey;
  labelEn: string;
  labelMl: string;
  descriptionEn: string;
  descriptionMl: string;
  dotClass: string;
  textClass: string;
  badgeClass: string;
}

export const REPORT_COLOR_TOKENS: Record<ReportColorKey, ReportColorToken> = {
  income: {
    key: 'income',
    labelEn: 'Income / Recovery / Positive',
    labelMl: 'വരവ് / തിരികെ വന്ന തുക',
    descriptionEn: 'Sales, receipts, recovered capital, or positive available balance.',
    descriptionMl: 'വിൽപ്പന, വരവ്, തിരികെ വന്ന ക്യാപിറ്റൽ, ബാക്കി തുക.',
    dotClass: 'bg-emerald-500 dark:bg-emerald-400',
    textClass: 'text-emerald-700 dark:text-emerald-400',
    badgeClass:
      'border border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/60 dark:bg-emerald-950/40 dark:text-emerald-300',
  },
  expense: {
    key: 'expense',
    labelEn: 'Expense / Used / Outflow',
    labelMl: 'ചെലവ് / ഉപയോഗിച്ച തുക',
    descriptionEn: 'Expenses, fund used/returned, refunds, or negative overdraft balance.',
    descriptionMl: 'ചെലവ്, ഉപയോഗിച്ച തുക, തിരിച്ചുകൊടുത്തത്, ഓവർഡ്രാഫ്റ്റ് (−).',
    dotClass: 'bg-rose-500 dark:bg-rose-400',
    textClass: 'text-rose-700 dark:text-rose-400',
    badgeClass:
      'border border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-800/60 dark:bg-rose-950/40 dark:text-rose-300',
  },
  credit: {
    key: 'credit',
    labelEn: 'Fund Credit',
    labelMl: 'പുതിയ ഫണ്ട് ക്രെഡിറ്റ്',
    descriptionEn: 'Fresh investor capital added to the fund pool.',
    descriptionMl: 'ഇൻവെസ്റ്റർ പുതുതായി നിക്ഷേപിച്ച തുക.',
    dotClass: 'bg-indigo-500 dark:bg-indigo-400',
    textClass: 'text-indigo-700 dark:text-indigo-400',
    badgeClass:
      'border border-indigo-200 bg-indigo-50 text-indigo-800 dark:border-indigo-800/60 dark:bg-indigo-950/40 dark:text-indigo-300',
  },
  purchase: {
    key: 'purchase',
    labelEn: 'Vehicle Purchase',
    labelMl: 'വാഹനം വാങ്ങിയത്',
    descriptionEn: 'Capital committed to purchase a vehicle asset.',
    descriptionMl: 'വാഹനം വാങ്ങാൻ ഉപയോഗിച്ച തുക.',
    dotClass: 'bg-amber-500 dark:bg-amber-400',
    textClass: 'text-amber-700 dark:text-amber-400',
    badgeClass:
      'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/60 dark:bg-amber-950/40 dark:text-amber-300',
  },
  adjustment: {
    key: 'adjustment',
    labelEn: 'Fund Adjustment',
    labelMl: 'അഡ്ജസ്റ്റ്‌മെന്റ് / തിരുത്തൽ',
    descriptionEn: 'Correction, reversal, or stock-return fund release.',
    descriptionMl: 'തിരുത്തൽ, റിവേഴ്‌സൽ, അല്ലെങ്കിൽ ഫണ്ട് അഡ്ജസ്റ്റ്‌മെന്റ്.',
    dotClass: 'bg-slate-400 dark:bg-zinc-400',
    textClass: 'text-slate-700 dark:text-zinc-300',
    badgeClass:
      'border border-slate-200 bg-slate-100 text-slate-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300',
  },
  running_capital: {
    key: 'running_capital',
    labelEn: 'Running Capital',
    labelMl: 'റണ്ണിംഗ് ക്യാപിറ്റൽ',
    descriptionEn: 'Company own capital tracked separately from Investor Fund.',
    descriptionMl: 'കമ്പനി സ്വന്തമായി ഇറക്കിയ പണം (Investor Fund-ൽ നിന്ന് വേറെ).',
    dotClass: 'bg-violet-500 dark:bg-violet-400',
    textClass: 'text-violet-700 dark:text-violet-400',
    badgeClass:
      'border border-violet-200 bg-violet-50 text-violet-800 dark:border-violet-800/60 dark:bg-violet-950/40 dark:text-violet-300',
  },
};

const COLOR_ORDER: ReportColorKey[] = [
  'income',
  'expense',
  'credit',
  'purchase',
  'running_capital',
  'adjustment',
];

function parseNumeric(raw: unknown): number | null {
  if (raw === undefined || raw === null || raw === '') return null;
  if (typeof raw === 'number') return Number.isFinite(raw) ? raw : null;
  const cleaned = String(raw).replace(/[₹,\s]/g, '');
  if (!cleaned || cleaned === '—' || cleaned === '-') return null;
  const num = Number(cleaned);
  return Number.isFinite(num) ? num : null;
}

export function classifyActivityColorKey(rawLabel: unknown): ReportColorKey | null {
  if (rawLabel === undefined || rawLabel === null || rawLabel === '') return null;
  const label = String(rawLabel).trim().toLowerCase();
  if (!label) return null;
  if (label.includes('fund credit') || label.includes('capital credit')) return 'credit';
  if (label.includes('adjustment') || label.includes('release') || label.includes('reversal')) {
    return 'adjustment';
  }
  if (label.includes('purchase')) return 'purchase';
  if (
    label.includes('recovery') ||
    label.includes('recovered') ||
    label.includes('sale') ||
    label.includes('income') ||
    label.includes('receipt')
  ) {
    return 'income';
  }
  if (
    label.includes('expense') ||
    label.includes('principal return') ||
    label.includes('refund') ||
    label.includes('outflow') ||
    label.includes('payment')
  ) {
    return 'expense';
  }
  return null;
}

export function getActivityBadgeClass(rawLabel: unknown): string | null {
  const key = classifyActivityColorKey(rawLabel);
  return key ? REPORT_COLOR_TOKENS[key].badgeClass : null;
}

export function getAmountColorKey(
  colKey: string,
  rawVal: unknown,
  row?: Record<string, unknown>,
): ReportColorKey | null {
  const num = parseNumeric(rawVal);
  if (num === null) return null;

  const key = colKey.toLowerCase();

  // Negative numbers on balance / available / net / adjustment columns always signal outflow/overdraft.
  if (num < 0 && !key.includes('running_capital')) {
    return 'expense';
  }
  if (num === 0) return null;

  if (key.includes('running_capital')) return 'running_capital';
  if (key === 'purchase_cost' || key.includes('purchase')) return 'purchase';

  if (
    key === 'invested_amount' ||
    key === 'sale_price' ||
    key === 'inflow' ||
    key.includes('recovered') ||
    key.includes('receipt') ||
    key === 'available' ||
    key === 'available_fund'
  ) {
    const entryType = row?.entry_type;
    if (key === 'invested_amount' && String(entryType ?? '').toLowerCase().includes('credit')) {
      return 'credit';
    }
    return 'income';
  }

  if (
    key === 'used_amount' ||
    key === 'expense_cost' ||
    key === 'outflow' ||
    key.includes('expense') ||
    key.includes('refund') ||
    key.includes('returned')
  ) {
    return 'expense';
  }

  if (key === 'amount') {
    const rowStageKey = classifyActivityColorKey(row?.stage ?? row?.entry_type ?? row?.category);
    if (rowStageKey) return rowStageKey;
  }

  return null;
}

export function getAmountTextClass(
  colKey: string,
  rawVal: unknown,
  row?: Record<string, unknown>,
): string | null {
  const key = getAmountColorKey(colKey, rawVal, row);
  return key ? REPORT_COLOR_TOKENS[key].textClass : null;
}

export function getSummaryCardValueClass(label: string, value: string): string | null {
  const lower = label.toLowerCase();
  const num = parseNumeric(value);
  if (num !== null && num < 0) return REPORT_COLOR_TOKENS.expense.textClass;
  if (lower.includes('credit') || lower.includes('total invested')) {
    return REPORT_COLOR_TOKENS.credit.textClass;
  }
  if (lower.includes('recover') || lower.includes('sale') || lower.includes('income') || lower.includes('available')) {
    return REPORT_COLOR_TOKENS.income.textClass;
  }
  if (lower.includes('expense') || lower.includes('used') || lower.includes('returned') || lower.includes('outflow')) {
    return REPORT_COLOR_TOKENS.expense.textClass;
  }
  if (lower.includes('purchase')) {
    return REPORT_COLOR_TOKENS.purchase.textClass;
  }
  if (lower.includes('running capital')) {
    return REPORT_COLOR_TOKENS.running_capital.textClass;
  }
  return null;
}

export function isBadgeColumn(colKey: string): boolean {
  const key = colKey.toLowerCase();
  return key === 'entry_type' || key === 'stage';
}

export function resolveActiveColorHints(
  columns: ReportColumn[],
  rows: Record<string, unknown>[],
  summary: { label: string; value: string }[] = [],
): ReportColorKey[] {
  const found = new Set<ReportColorKey>();

  for (const col of columns) {
    const key = col.key.toLowerCase();
    if (key.includes('running_capital')) found.add('running_capital');
    if (key === 'purchase_cost' || key.includes('purchase')) found.add('purchase');
    if (
      key === 'invested_amount' ||
      key === 'sale_price' ||
      key === 'inflow' ||
      key.includes('recovered') ||
      key.includes('receipt')
    ) {
      found.add('income');
    }
    if (
      key === 'used_amount' ||
      key === 'expense_cost' ||
      key === 'outflow' ||
      key.includes('expense') ||
      key.includes('refund') ||
      key.includes('returned')
    ) {
      found.add('expense');
    }
  }

  for (const row of rows) {
    for (const field of ['entry_type', 'stage']) {
      const k = classifyActivityColorKey(row[field]);
      if (k) found.add(k);
    }
    for (const col of columns) {
      if (col.format === 'currency') {
        const k = getAmountColorKey(col.key, row[col.key], row);
        if (k) found.add(k);
      }
    }
  }

  for (const card of summary) {
    const lower = card.label.toLowerCase();
    const num = parseNumeric(card.value);
    if (num !== null && num < 0) found.add('expense');
    if (lower.includes('credit') || lower.includes('total invested')) found.add('credit');
    if (lower.includes('recover') || lower.includes('sale') || lower.includes('income')) {
      found.add('income');
    }
    if (lower.includes('expense') || lower.includes('used') || lower.includes('returned')) {
      found.add('expense');
    }
    if (lower.includes('purchase')) found.add('purchase');
    if (lower.includes('running capital')) found.add('running_capital');
  }

  return COLOR_ORDER.filter((k) => found.has(k));
}
