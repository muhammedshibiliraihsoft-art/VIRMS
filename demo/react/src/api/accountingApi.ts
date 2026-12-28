import { requestApi, ApiMethod } from './client';
import { acquireIdempotencyIntent, releaseIdempotencyIntent } from './idempotency';

export type AccountingEventType =
  | 'INCOME'
  | 'EXPENSE'
  | 'RECEIPT'
  | 'PAYMENT'
  | 'OPENING_BALANCE'
  | 'TRANSFER'
  | 'CAPITAL_INFLOW' | 'CAPITAL_OUTFLOW' | 'VEHICLE_PAYMENT' | 'VEHICLE_RECEIPT'
  | 'VEHICLE_REFUND_IN' | 'PURCHASE_REFUND_IN' | 'VEHICLE_SALE_RECEIPT' | 'VEHICLE_SALE_REFUND'
  | 'VEHICLE_COMPANY_SHARE' | 'VEHICLE_COMPANY_LOSS'
  | 'GARAGE_RECEIPT' | 'GARAGE_COST_PAYMENT' | 'GARAGE_COST_REFUND' | 'LABOUR_PAYMENT'
  | 'OWNER_DISTRIBUTION_PAYMENT'
  | 'INVESTOR_PROFIT_PAYMENT' | 'INVESTOR_INTERIM_PAYMENT' | 'INVESTOR_PROFIT_RECOVERY'
  | 'INVESTOR_EXIT_LOSS_RECOVERY' | 'INVESTOR_EXIT_OVERDRAFT_RECOVERY' | 'INVESTOR_EXIT_PROFIT_PAYMENT'
  | 'EXIT_OVERPAY_REPAY' | 'EXIT_OVERPAY_REFUND' | 'INVESTOR_INTERIM_REVERSAL'
  | 'CAPITAL_INFLOW_REVERSAL' | 'CAPITAL_INFLOW_AMENDMENT' | 'VEHICLE_PAYMENT_REVERSAL';

export interface AccountingEventRow {
  id: string;
  company_id: string;
  branch_id: string | null;
  branch_name: string | null;
  event_type: AccountingEventType;
  amount: string;
  currency: 'INR';
  category_id: string | null;
  category_name: string | null;
  description: string;
  source_reference: string;
  effective_at: string;
  recorded_at: string;
  actor_id: string;
  effect_sign: 1 | -1;
  reversal_of_id: string | null;
  replaces_event_id: string | null;
  account_id?: string;
  from_account_id?: string;
  to_account_id?: string;
}

export interface AccountingEventDetail extends AccountingEventRow {
  movements: Array<{ id: string; account_id: string; account_label: string; delta: string }>;
  applications: Array<{
    id: string;
    source_event_id: string;
    target_event_id: string;
    amount: string;
    effect_sign: 1 | -1;
    reversal_of_id: string | null;
    recorded_at: string;
    reason: string;
  }>;
  reversal_event_ids: string[];
  replacement_event_ids: string[];
  outstanding_amount?: string;
}

export interface AccountingAccount {
  id: string;
  account_type: 'CASH' | 'BANK';
  label: string;
  is_active: boolean;
  has_history?: boolean;
  current_balance?: string;
  balance_as_of?: string;
}

export type AccountingCategoryKind =
  | 'INCOME'
  | 'EXPENSE'
  | 'VEHICLE_EXPENSE'
  | 'GARAGE_COST'
  | 'INVENTORY_PRODUCT';

export interface AccountingCategory {
  id: string;
  kind: AccountingCategoryKind;
  label: string;
  is_active: boolean;
}

export interface AccountingBranch {
  id: string;
  tenant_id: string;
  name: string;
}

export interface AccountingPage<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface AccountingResult {
  period: 'monthly' | 'h1' | 'h2' | 'annual';
  year: number;
  month: number | null;
  period_start: string;
  period_end: string;
  branch_id: string | null;
  timezone: 'Asia/Kolkata';
  starts_at: string;
  ends_before: string;
  income_amount: string;
  expense_amount: string;
  accounting_result_amount: string;
  income_event_count: number;
  expense_event_count: number;
  actual_receipts_amount: string;
  actual_payments_amount: string;
  transaction_event_count: number;
  cash_inflow_amount: string;
  cash_outflow_amount: string;
  net_movement_amount: string;
  corrected_event_count: number;
  reversal_event_count: number;
  reallocation_event_count: number;
  source_version: string | null;
  currency: 'INR';
  scope: 'recorded_accounting_events';
}

export interface AccountingMonthlyTrendPoint {
  period: string;
  label: string;
  income_amount: string;
  expense_amount: string;
}

export interface AccountingMonthlyTrend {
  company_id: string;
  branch_id: string | null;
  timezone: 'Asia/Kolkata';
  monthly_trend: AccountingMonthlyTrendPoint[];
}

export interface CompanyPeriodConfirmation {
  id: string; period_type: 'h1' | 'h2' | 'annual'; period_start: string; period_end: string;
  version: number; previous_id: string | null; source_version: string; accounting_result: string;
  prior_loss_carried_forward: string; loss_carried_forward: string; positive_after_loss: string;
  distributable_amount: string; liabilities_reviewed: boolean; liability_review_reason: string;
  owner_split_configuration_id: string | null;
  owner_allocation_snapshot: Array<{ recipient_id: string; recipient_label: string; percentage: string; amount: string; paid_amount?: string; outstanding_amount?: string; payment_review_required?: boolean }>;
  reason: string; confirmed_at: string; confirmed_by_id: string;
  source_current?: boolean; is_latest?: boolean;
}

const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const eventTypes = new Set<AccountingEventType>([
  'INCOME', 'EXPENSE', 'RECEIPT', 'PAYMENT', 'OPENING_BALANCE', 'TRANSFER',
  'CAPITAL_INFLOW', 'CAPITAL_OUTFLOW', 'VEHICLE_PAYMENT', 'VEHICLE_RECEIPT',
  'VEHICLE_REFUND_IN', 'PURCHASE_REFUND_IN', 'VEHICLE_SALE_RECEIPT', 'VEHICLE_SALE_REFUND', 'VEHICLE_COMPANY_SHARE', 'VEHICLE_COMPANY_LOSS', 'GARAGE_RECEIPT', 'GARAGE_COST_PAYMENT', 'GARAGE_COST_REFUND', 'LABOUR_PAYMENT', 'OWNER_DISTRIBUTION_PAYMENT',
  'INVESTOR_PROFIT_PAYMENT', 'INVESTOR_INTERIM_PAYMENT', 'INVESTOR_PROFIT_RECOVERY', 'INVESTOR_EXIT_LOSS_RECOVERY', 'INVESTOR_EXIT_OVERDRAFT_RECOVERY', 'INVESTOR_EXIT_PROFIT_PAYMENT', 'EXIT_OVERPAY_REPAY', 'EXIT_OVERPAY_REFUND', 'INVESTOR_INTERIM_REVERSAL',
  'CAPITAL_INFLOW_REVERSAL', 'CAPITAL_INFLOW_AMENDMENT', 'VEHICLE_PAYMENT_REVERSAL',
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function isEventRow(value: unknown): value is AccountingEventRow {
  if (!isRecord(value)) return false;
  return (
    typeof value.id === 'string' && uuidPattern.test(value.id) &&
    typeof value.company_id === 'string' && uuidPattern.test(value.company_id) &&
    (value.branch_id === null || (typeof value.branch_id === 'string' && uuidPattern.test(value.branch_id))) &&
    (value.branch_name === null || typeof value.branch_name === 'string') &&
    typeof value.event_type === 'string' && eventTypes.has(value.event_type as AccountingEventType) &&
    typeof value.amount === 'string' && /^-?\d+\.\d{2}$/.test(value.amount) &&
    value.currency === 'INR' &&
    (value.category_id === null || (typeof value.category_id === 'string' && uuidPattern.test(value.category_id))) &&
    (value.category_name === null || typeof value.category_name === 'string') &&
    typeof value.description === 'string' && typeof value.source_reference === 'string' &&
    typeof value.effective_at === 'string' && typeof value.recorded_at === 'string' &&
    typeof value.actor_id === 'string' && uuidPattern.test(value.actor_id) &&
    (value.effect_sign === 1 || value.effect_sign === -1) &&
    (value.reversal_of_id === null || (typeof value.reversal_of_id === 'string' && uuidPattern.test(value.reversal_of_id))) &&
    (value.replaces_event_id === null || (typeof value.replaces_event_id === 'string' && uuidPattern.test(value.replaces_event_id)))
  );
}

function parsePage<T>(value: unknown, parseRow: (row: unknown) => row is T): AccountingPage<T> {
  if (!isRecord(value) || typeof value.count !== 'number' || !Array.isArray(value.results) || !value.results.every(parseRow)) {
    throw new Error('Invalid Accounting page response.');
  }
  if (!(value.next === null || typeof value.next === 'string') || !(value.previous === null || typeof value.previous === 'string')) {
    throw new Error('Invalid Accounting page response.');
  }
  return value as unknown as AccountingPage<T>;
}

function companyPath(companyId: string, suffix: string): string {
  if (!uuidPattern.test(companyId)) throw new Error('A valid Company identity is required.');
  return `tenants/${encodeURIComponent(companyId)}/accounting/${suffix}`;
}

export function accountingCorrectionPath(
  eventType: AccountingEventType,
  eventId: string,
  outcome: 'REVERSE_ONLY' | 'REVERSE_AND_REPLACE',
): string {
  if (!uuidPattern.test(eventId)) throw new Error('A valid Accounting event identity is required.');
  const id = encodeURIComponent(eventId);
  if (eventType === 'INCOME' || eventType === 'EXPENSE') return `events/${id}/corrections/`;
  if (eventType === 'RECEIPT') return `receipts/${id}/corrections/`;
  if (eventType === 'PAYMENT') return `payments/${id}/corrections/`;
  if (eventType === 'OPENING_BALANCE') return `opening-balances/${id}/corrections/`;
  if (eventType === 'TRANSFER') return outcome === 'REVERSE_ONLY'
    ? `transfers/${id}/reversals/` : `transfers/${id}/corrections/`;
  throw new Error('This source event must be corrected through its owning workflow.');
}

export function parseAccountingEventsPage(value: unknown): AccountingPage<AccountingEventRow> {
  return parsePage(value, isEventRow);
}

export function parseAccountingEventDetail(value: unknown): AccountingEventDetail {
  if (!isEventRow(value) || !isRecord(value)) throw new Error('Invalid Accounting event response.');
  if (
    !Array.isArray(value.movements) ||
    !Array.isArray(value.applications) ||
    !Array.isArray(value.reversal_event_ids) ||
    !Array.isArray(value.replacement_event_ids)
  ) {
    throw new Error('Invalid Accounting event response.');
  }
  return value as unknown as AccountingEventDetail;
}

function isAccount(value: unknown): value is AccountingAccount {
  return isRecord(value) && typeof value.id === 'string' && uuidPattern.test(value.id) &&
    (value.account_type === 'CASH' || value.account_type === 'BANK') &&
    typeof value.label === 'string' && typeof value.is_active === 'boolean';
}

const CATEGORY_KINDS = new Set<string>([
  'INCOME',
  'EXPENSE',
  'VEHICLE_EXPENSE',
  'GARAGE_COST',
  'INVENTORY_PRODUCT',
]);

function isCategory(value: unknown): value is AccountingCategory {
  return isRecord(value) && typeof value.id === 'string' && uuidPattern.test(value.id) &&
    typeof value.kind === 'string' && CATEGORY_KINDS.has(value.kind) &&
    typeof value.label === 'string' && typeof value.is_active === 'boolean';
}

function isBranch(value: unknown): value is AccountingBranch {
  return isRecord(value) && typeof value.id === 'string' && uuidPattern.test(value.id) &&
    typeof value.tenant_id === 'string' && uuidPattern.test(value.tenant_id) &&
    typeof value.name === 'string';
}

export async function accountingEvents(
  companyId: string,
  options: { page?: number; eventType?: AccountingEventType; branchId?: string; currentOnly?: boolean; search?: string },
  signal?: AbortSignal,
): Promise<AccountingPage<AccountingEventRow>> {
  const params = new URLSearchParams();
  if (options.page && options.page > 1) params.set('page', String(options.page));
  if (options.eventType) params.set('event_type', options.eventType);
  if (options.branchId) params.set('branch_id', options.branchId);
  if (options.currentOnly) params.set('current_only', 'true');
  if (options.search?.trim()) params.set('search', options.search.trim());
  const query = params.toString();
  const value = await requestApi<unknown>(`${companyPath(companyId, 'events/')}${query ? `?${query}` : ''}`, { signal });
  return parseAccountingEventsPage(value);
}

export async function accountingEvent(
  companyId: string,
  eventId: string,
  signal?: AbortSignal,
): Promise<AccountingEventDetail> {
  const value = await requestApi<unknown>(companyPath(companyId, `events/${encodeURIComponent(eventId)}/`), { signal });
  const result = parseAccountingEventDetail(value);
  if (result.company_id !== companyId || result.id !== eventId) throw new Error('Invalid Accounting event response.');
  return result;
}

async function allPages<T>(
  companyId: string,
  suffix: string,
  parseRow: (row: unknown) => row is T,
  signal?: AbortSignal,
): Promise<T[]> {
  const results: T[] = [];
  for (let page = 1; page <= 1000; page += 1) {
    const value = await requestApi<unknown>(`${companyPath(companyId, suffix)}${page > 1 ? `?page=${page}` : ''}`, { signal });
    const response = parsePage(value, parseRow);
    results.push(...response.results);
    if (!response.next) return results;
  }
  throw new Error('Accounting page limit exceeded.');
}

export const accountingAccounts = (companyId: string, signal?: AbortSignal) =>
  allPages(companyId, 'accounts/', isAccount, signal);

export const accountingCategories = (companyId: string, signal?: AbortSignal) =>
  allPages(companyId, 'categories/', isCategory, signal);

export const accountingBranches = (companyId: string, signal?: AbortSignal) =>
  allPages(companyId, 'branches/', isBranch, signal);

export async function accountingResult(
  companyId: string,
  params: { period: AccountingResult['period']; year: number; month?: number; branchId?: string },
  signal?: AbortSignal,
): Promise<AccountingResult> {
  const query = new URLSearchParams({ period: params.period, year: String(params.year) });
  if (params.month) query.set('month', String(params.month));
  if (params.branchId) query.set('branch_id', params.branchId);
  const value = await requestApi<unknown>(`${companyPath(companyId, 'reports/accounting-result/')}?${query}`, { signal });
  if (
    !isRecord(value) || value.year !== params.year || value.period !== params.period ||
    typeof value.period_start !== 'string' || typeof value.period_end !== 'string' ||
    typeof value.income_amount !== 'string' || typeof value.expense_amount !== 'string' ||
    typeof value.accounting_result_amount !== 'string' || value.timezone !== 'Asia/Kolkata' ||
    !Number.isInteger(value.income_event_count) || !Number.isInteger(value.expense_event_count) ||
    typeof value.actual_receipts_amount !== 'string' || typeof value.actual_payments_amount !== 'string' ||
    !Number.isInteger(value.transaction_event_count) || typeof value.cash_inflow_amount !== 'string' ||
    typeof value.cash_outflow_amount !== 'string' || typeof value.net_movement_amount !== 'string' ||
    !Number.isInteger(value.corrected_event_count) || !Number.isInteger(value.reversal_event_count) ||
    !Number.isInteger(value.reallocation_event_count) ||
    !(value.source_version === null || (typeof value.source_version === 'string' && /^[0-9a-f]{64}$/.test(value.source_version))) ||
    value.scope !== 'recorded_accounting_events'
  ) {
    throw new Error('Invalid Accounting result response.');
  }
  return value as unknown as AccountingResult;
}

export async function accountingMonthlyTrend(
  companyId: string,
  branchId?: string,
  signal?: AbortSignal,
): Promise<AccountingMonthlyTrend> {
  const query = new URLSearchParams();
  if (branchId) query.set('branch_id', branchId);
  const suffix = `reports/accounting-monthly-trend/${query.size ? `?${query}` : ''}`;
  const value = await requestApi<unknown>(companyPath(companyId, suffix), { signal });
  if (!isRecord(value) || typeof value.company_id !== 'string' || !uuidPattern.test(value.company_id) ||
      !(value.branch_id === null || (typeof value.branch_id === 'string' && uuidPattern.test(value.branch_id))) ||
      value.timezone !== 'Asia/Kolkata' || !Array.isArray(value.monthly_trend) || value.monthly_trend.length !== 8) {
    throw new Error('Invalid Accounting monthly trend response.');
  }
  const monthlyTrend = value.monthly_trend.map((entry) => {
    if (!isRecord(entry) || typeof entry.period !== 'string' || !/^\d{4}-\d{2}$/.test(entry.period) ||
        typeof entry.label !== 'string' || typeof entry.income_amount !== 'string' || !/^-?\d+\.\d{2}$/.test(entry.income_amount) ||
        typeof entry.expense_amount !== 'string' || !/^-?\d+\.\d{2}$/.test(entry.expense_amount)) {
      throw new Error('Invalid Accounting monthly trend point.');
    }
    return entry as unknown as AccountingMonthlyTrendPoint;
  });
  return { ...value, monthly_trend: monthlyTrend } as unknown as AccountingMonthlyTrend;
}

export async function companyPeriodConfirmations(companyId: string, signal?: AbortSignal) {
  const value = await requestApi<unknown>(companyPath(companyId, 'company-period-confirmations/'), { signal });
  if (!isRecord(value) || !Array.isArray(value.confirmations) || !Array.isArray(value.history)) throw new Error('Invalid Company period confirmation response.');
  return { confirmations: value.confirmations.map(parseCompanyPeriodConfirmation), history: value.history.map(parseCompanyPeriodConfirmation) };
}

function parseCompanyPeriodConfirmation(value: unknown): CompanyPeriodConfirmation {
  const money = /^\d+\.\d{2}$/;
  const signedMoney = /^-?\d+\.\d{2}$/;
  if (!isRecord(value) || typeof value.id !== 'string' || !uuidPattern.test(value.id) ||
      !['h1', 'h2', 'annual'].includes(String(value.period_type)) ||
      typeof value.period_start !== 'string' || typeof value.period_end !== 'string' ||
      !Number.isInteger(value.version) || (value.version as number) < 1 ||
      !(value.previous_id === null || (typeof value.previous_id === 'string' && uuidPattern.test(value.previous_id))) ||
      !(value.carryforward_source_id === null || (typeof value.carryforward_source_id === 'string' && uuidPattern.test(value.carryforward_source_id))) ||
      typeof value.source_version !== 'string' || !/^[0-9a-f]{64}$/.test(value.source_version) ||
      typeof value.accounting_result !== 'string' || !signedMoney.test(value.accounting_result) ||
      !['prior_loss_carried_forward', 'loss_carried_forward', 'positive_after_loss', 'distributable_amount'].every((key) => typeof value[key] === 'string' && money.test(value[key] as string)) ||
      typeof value.liabilities_reviewed !== 'boolean' || typeof value.liability_review_reason !== 'string' ||
      typeof value.reason !== 'string' || typeof value.confirmed_at !== 'string' ||
      typeof value.confirmed_by_id !== 'string' || !uuidPattern.test(value.confirmed_by_id) ||
      !(value.owner_split_configuration_id === null || (typeof value.owner_split_configuration_id === 'string' && uuidPattern.test(value.owner_split_configuration_id))) ||
      !Array.isArray(value.owner_allocation_snapshot) || !value.owner_allocation_snapshot.every((item) => isRecord(item) && typeof item.recipient_id === 'string' && uuidPattern.test(item.recipient_id) && typeof item.recipient_label === 'string' && typeof item.percentage === 'string' && /^\d+(\.\d+)?$/.test(item.percentage) && typeof item.amount === 'string' && money.test(item.amount) && (item.paid_amount === undefined || (typeof item.paid_amount === 'string' && money.test(item.paid_amount))) && (item.outstanding_amount === undefined || (typeof item.outstanding_amount === 'string' && money.test(item.outstanding_amount))) && (item.payment_review_required === undefined || typeof item.payment_review_required === 'boolean')) ||
      (value.source_current !== undefined && typeof value.source_current !== 'boolean') ||
      (value.is_latest !== undefined && typeof value.is_latest !== 'boolean')) throw new Error('Invalid Company period confirmation record.');
  return value as unknown as CompanyPeriodConfirmation;
}

export async function confirmCompanyPeriod(companyId: string, userId: string, input: {
  period_type: 'h1' | 'h2' | 'annual'; year: number; expected_source_version: string;
  distributable_amount: string; liabilities_reviewed: true; liability_review_reason: string; reason: string;
}) {
  if (!/^[0-9a-f]{64}$/.test(input.expected_source_version)) throw new Error('Company period sources must be reloaded before confirmation.');
  const result = await accountingMutation<unknown>(companyId, userId, 'company-period-confirmations/', 'POST', input);
  return parseCompanyPeriodConfirmation(result);
}

export async function recordOwnerDistributionPayment(companyId: string, userId: string, confirmationId: string, input: {
  recipient_id: string; branch_id: string; account_id: string; amount: string; effective_at: string;
  expected_source_version: string; reason: string;
}) {
  if (!uuidPattern.test(confirmationId) || !uuidPattern.test(input.recipient_id) || !uuidPattern.test(input.branch_id) || !uuidPattern.test(input.account_id)) throw new Error('Select a current Owner, Branch and Cash/Bank account.');
  if (!/^\d+\.\d{2}$/.test(input.amount) || !/^[0-9a-f]{64}$/.test(input.expected_source_version)) throw new Error('Reload the current distribution before recording payment.');
  const result = await accountingMutation<unknown>(companyId, userId,
    `company-period-confirmations/${confirmationId}/owner-payments/`, 'POST', input);
  if (!isRecord(result) || typeof result.id !== 'string' || !uuidPattern.test(result.id) ||
      result.confirmation_id !== confirmationId || result.recipient_id !== input.recipient_id ||
      typeof result.accounting_event_id !== 'string' || !uuidPattern.test(result.accounting_event_id) ||
      typeof result.movement_id !== 'string' || !uuidPattern.test(result.movement_id) ||
      typeof result.outstanding_amount !== 'string' || !/^\d+\.\d{2}$/.test(result.outstanding_amount)) throw new Error('Owner payment response could not be verified. Refresh the Company period records.');
  return result as { id: string; confirmation_id: string; recipient_id: string; accounting_event_id: string; movement_id: string; outstanding_amount: string };
}

export async function accountingMutation<T>(
  companyId: string,
  userId: string,
  path: string,
  method: Extract<ApiMethod, 'POST' | 'PATCH'>,
  body: unknown,
): Promise<T> {
  const { key, storageKey } = await acquireIdempotencyIntent(
    'accounting',
    [companyId, userId],
    method,
    path,
    body,
    'Accounting changes cannot be saved because browser retry storage is unavailable.',
  );
  const result = await requestApi<T>(companyPath(companyId, path), {
    method,
    body,
    headers: { 'Idempotency-Key': key },
  });
  releaseIdempotencyIntent(storageKey, key);
  return result;
}

export type BalanceBreakdownMetric =
  | 'total_balance'
  | 'company_liquidity'
  | 'investor_pool_available'
  | 'company_income'
  | 'company_expense'
  | 'company_net_result';

export interface BalanceBreakdownItem {
  id: string;
  title: string;
  subtitle: string;
  date: string | null;
  pool: 'INVESTOR' | 'COMPANY' | 'ACCOUNT';
  original_amount: string;
  used_amount: string;
  remaining_amount: string;
  status: 'AVAILABLE' | 'PARTIAL' | 'DEPLETED' | 'DEFICIT';
}

export interface BalanceBreakdownGroup {
  key: string;
  title: string;
  subtotal: string;
  items: BalanceBreakdownItem[];
}

export interface BalanceBreakdownResponse {
  metric: BalanceBreakdownMetric;
  label: string;
  method: string;
  as_of: string;
  total_amount: string;
  items_sum: string;
  reconciled: boolean;
  groups: BalanceBreakdownGroup[];
}

export async function accountingBalanceBreakdown(
  companyId: string,
  metric: BalanceBreakdownMetric,
  branchId?: string,
  signal?: AbortSignal,
): Promise<BalanceBreakdownResponse> {
  const params = new URLSearchParams({ metric });
  if (branchId) params.set('branch_id', branchId);
  return requestApi<BalanceBreakdownResponse>(
    `${companyPath(companyId, 'balance-breakdown/')}?${params.toString()}`,
    { signal },
  );
}

export type PendingConfirmationCategoryCode =
  | 'FUND_RECONCILIATION'
  | 'REFUND_REVIEW'
  | 'CAPITAL_RECOVERY'
  | 'RESULT_CONFIRMATION'
  | 'INVESTOR_EXIT'
  | 'INTERIM_DUE'
  | 'PROFIT_PAYOUT'
  | 'GARAGE_BILLING';

export type PendingConfirmationPriority = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW';

export interface PendingConfirmationCategorySummary {
  code: PendingConfirmationCategoryCode;
  label: string;
  count: number;
}

export interface PendingConfirmationItem {
  id: string;
  category: PendingConfirmationCategoryCode;
  category_label: string;
  priority: PendingConfirmationPriority;
  title: string;
  subtitle: string;
  amount: string | null;
  branch_id: string | null;
  branch_name: string | null;
  target_route: string;
  target_vehicle_id: string | null;
  target_investor_id: string | null;
  created_at: string | null;
}

export interface PendingConfirmationsResponse {
  total_count: number;
  critical_count: number;
  categories: PendingConfirmationCategorySummary[];
  items: PendingConfirmationItem[];
}

export async function accountingPendingConfirmations(
  companyId: string,
  branchId?: string,
  signal?: AbortSignal,
): Promise<PendingConfirmationsResponse> {
  const params = new URLSearchParams();
  if (branchId) params.set('branch_id', branchId);
  const query = params.toString();
  return requestApi<PendingConfirmationsResponse>(
    `${companyPath(companyId, 'pending-confirmations/')}${query ? `?${query}` : ''}`,
    { signal },
  );
}
