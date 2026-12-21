import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ArrowDownLeft,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Printer,
  RotateCcw,
  Search,
  Wallet,
} from 'lucide-react';
import {
  phase5Api,
  type InvestorVehicleLedgerParams,
  type InvestorVehicleLedgerRow,
  type LedgerRowAction,
  type Phase5Investor,
} from '../../api/phase5Api';
import { queryKeys } from '../../api/queryKeys';
import { PageKpiRow, type PageKpiItem } from './PageKpiRow';
import {
  LOCKED_TABLE_TBODY_CLASS,
  LOCKED_TABLE_THEAD_CLASS,
  LockedTableShell,
} from './LockedTableShell';
import { FormalPrintModal } from './FormalPrintModal';
import type { FormalDocumentSpec } from '../../utils/formalPrint';

interface BranchOption {
  id: string;
  name: string;
}

interface InvestorVehicleLedgerViewProps {
  userId: string;
  companyId: string;
  companyName: string;
  branches: BranchOption[];
  investors: Phase5Investor[];
  defaultBranchId?: string;
  onRowAction: (row: InvestorVehicleLedgerRow, action: LedgerRowAction) => void;
  onOverdraftRefill: (resultId: string, remainingProfit: string, overdraftAmount: string) => void;
  onOpenVehicleWorkspace: (vehicleId: string) => void;
}

function formatINR(value: string | null | undefined): string {
  const num = Number(value ?? '0');
  if (!Number.isFinite(num)) return '₹0.00';
  const sign = num < 0 ? '-' : '';
  return `${sign}₹${Math.abs(num).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatDateTime(iso: string): string {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function actionButtonClass(actionKey: LedgerRowAction['key'], enabled: boolean): string {
  const base = 'inline-flex h-7 items-center whitespace-nowrap rounded-lg border px-2.5 text-[10px] font-bold transition';
  if (!enabled) {
    return `${base} cursor-not-allowed border-gray-200 bg-gray-50 text-gray-400 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-600`;
  }
  if (['sale_receipt', 'purchase_pay', 'expense_pay'].includes(actionKey)) {
    return `${base} cursor-pointer border-[#18181b] bg-[#18181b] text-white hover:bg-zinc-800 dark:border-white dark:bg-white dark:text-black dark:hover:bg-zinc-200`;
  }
  if (['sale_reverse', 'purchase_reverse', 'expense_reverse', 'fund_credit_reverse'].includes(actionKey)) {
    return `${base} cursor-pointer border-rose-200 bg-rose-50/70 text-rose-700 hover:bg-rose-100 dark:border-rose-900/70 dark:bg-rose-950/30 dark:text-rose-300`;
  }
  return `${base} cursor-pointer border-[#e2d8ce] bg-white text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200 dark:hover:bg-zinc-800`;
}

function categoryBadgeClass(category: InvestorVehicleLedgerRow['category']): string {
  switch (category) {
    case 'fund_capital':
      return 'border-indigo-200 bg-indigo-50 text-indigo-800 dark:border-indigo-800 dark:bg-indigo-950/40 dark:text-indigo-200';
    case 'purchase':
      return 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200';
    case 'expense':
      return 'border-orange-200 bg-orange-50 text-orange-800 dark:border-orange-800 dark:bg-orange-950/40 dark:text-orange-200';
    case 'sale_receipt':
      return 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200';
    case 'profit_interim':
      return 'border-sky-200 bg-sky-50 text-sky-800 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-200';
    case 'refund_reversal':
      return 'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200';
    default:
      return 'border-gray-200 bg-gray-50 text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200';
  }
}

export const InvestorVehicleLedgerView: React.FC<InvestorVehicleLedgerViewProps> = ({
  userId,
  companyId,
  companyName,
  branches,
  investors,
  defaultBranchId = '',
  onRowAction,
  onOverdraftRefill,
  onOpenVehicleWorkspace,
}) => {
  const [investorId, setInvestorId] = useState<string>('all');
  const [vehicleId, setVehicleId] = useState<string>('');
  const [branchId, setBranchId] = useState<string>(defaultBranchId);
  const [fromDate, setFromDate] = useState<string>('');
  const [toDate, setToDate] = useState<string>('');
  const [direction, setDirection] = useState<'all' | 'inflow' | 'outflow'>('all');
  const [category, setCategory] = useState<NonNullable<InvestorVehicleLedgerParams['category']>>('all');
  const [search, setSearch] = useState<string>('');
  const [page, setPage] = useState<number>(1);
  const [printOpen, setPrintOpen] = useState<boolean>(false);

  const queryParams = useMemo<InvestorVehicleLedgerParams>(
    () => ({
      investorId,
      vehicleId: vehicleId || undefined,
      branchId: branchId || undefined,
      fromDate: fromDate || undefined,
      toDate: toDate || undefined,
      direction,
      category,
      search: search.trim() || undefined,
      page,
      pageSize: 50,
    }),
    [investorId, vehicleId, branchId, fromDate, toDate, direction, category, search, page],
  );

  const ledgerQuery = useQuery({
    queryKey: queryKeys.phase5.investorVehicleLedger(userId, companyId, queryParams),
    queryFn: ({ signal }) => phase5Api.investorVehicleLedger(companyId, queryParams, signal),
    enabled: Boolean(companyId),
  });

  const data = ledgerQuery.data;
  const isVehicleMode = Boolean(vehicleId);
  const vehicles = data?.vehicles ?? [];
  const rows = data?.results ?? [];
  const summary = data?.summary;
  const overdraft = data?.overdraft_refill;

  const kpiItems = useMemo<PageKpiItem[]>(() => {
    if (!summary) {
      return [
        { label: 'Total Inflows', value: '—' },
        { label: 'Total Outflows', value: '—' },
        { label: 'Net Cash Flow', value: '—' },
        { label: isVehicleMode ? 'Receivable' : 'Vehicles', value: '—' },
      ];
    }
    if (isVehicleMode) {
      return [
        { label: 'Vehicle Inflows', value: formatINR(summary.total_inflow), tone: 'success' },
        { label: 'Vehicle Outflows', value: formatINR(summary.total_outflow), tone: 'danger' },
        { label: 'Net Cash Flow', value: formatINR(summary.net_flow), tone: Number(summary.net_flow) >= 0 ? 'success' : 'danger' },
        {
          label: summary.asking_price ? 'Asking Price' : 'Pending Receivable',
          value: summary.asking_price ? formatINR(summary.asking_price) : formatINR(summary.pending_receivable),
          tone: 'default',
        },
      ];
    }
    return [
      { label: 'Total Inflows', value: formatINR(summary.total_inflow), tone: 'success' },
      { label: 'Total Outflows', value: formatINR(summary.total_outflow), tone: 'danger' },
      {
        label: investorId !== 'all' && investorId !== 'company' && summary.available_fund !== null
          ? 'Available Fund'
          : 'Net Cash Flow',
        value: investorId !== 'all' && investorId !== 'company' && summary.available_fund !== null
          ? formatINR(summary.available_fund)
          : formatINR(summary.net_flow),
        tone: Number(
          investorId !== 'all' && investorId !== 'company' && summary.available_fund !== null
            ? summary.available_fund
            : summary.net_flow,
        ) < 0 ? 'danger' : 'success',
      },
      { label: 'Scoped Vehicles', value: String(summary.vehicle_count) },
    ];
  }, [summary, isVehicleMode, investorId]);

  const handleInvestorChange = (nextInvestorId: string) => {
    setInvestorId(nextInvestorId);
    setVehicleId('');
    setPage(1);
  };

  const handleReset = () => {
    setInvestorId('all');
    setVehicleId('');
    setBranchId(defaultBranchId);
    setFromDate('');
    setToDate('');
    setDirection('all');
    setCategory('all');
    setSearch('');
    setPage(1);
  };

  const printSpec = useMemo<FormalDocumentSpec | null>(() => {
    if (!printOpen || !data) return null;
    const scopeLabel = data.scope.vehicle_registration
      ? `${data.scope.investor_name} · ${data.scope.vehicle_registration}`
      : data.scope.investor_name;
    return {
      companyName,
      title: `Investor Ledger — ${scopeLabel}`,
      subtitle: 'Scoped inflows, outflows, fund movements & vehicle transactions',
      documentCode: 'INVESTOR-LEDGER',
      orientation: 'landscape',
      kpis: kpiItems.map((k) => ({ label: k.label, value: k.value })),
      sections: [
        {
          title: 'Ledger Entries',
          columns: [
            { key: 'effective_at', label: 'Date', align: 'left', format: 'text' },
            { key: 'category_label', label: 'Type', align: 'left', format: 'text' },
            { key: 'investor_name', label: 'Investor', align: 'left', format: 'text' },
            { key: 'vehicle_ref', label: 'Vehicle / Ref', align: 'left', format: 'text' },
            { key: 'description', label: 'Description', align: 'left', format: 'text' },
            { key: 'account_label', label: 'Account', align: 'left', format: 'text' },
            { key: 'inflow', label: 'Inflow', align: 'right', format: 'currency' },
            { key: 'outflow', label: 'Outflow', align: 'right', format: 'currency' },
          ],
          rows: rows.map((row) => ({
            effective_at: formatDateTime(row.effective_at),
            category_label: row.category_label,
            investor_name: row.investor_name,
            vehicle_ref: row.vehicle_registration ?? row.reference,
            description: row.description,
            account_label: row.account_label,
            inflow: Number(row.inflow) > 0 ? row.inflow : '',
            outflow: Number(row.outflow) > 0 ? row.outflow : '',
          })),
          totals: {
            effective_at: 'Cash Total',
            inflow: data.summary.total_inflow,
            outflow: data.summary.total_outflow,
          },
        },
      ],
    };
  }, [printOpen, data, companyName, kpiItems, rows]);

  return (
    <div className="flex flex-col gap-3">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h1 className="text-base font-extrabold text-gray-950 dark:text-white">Investor Ledger</h1>
          <p className="text-[11px] text-gray-500 dark:text-gray-400">
            Scope: <strong className="text-gray-800 dark:text-gray-200">{data?.scope.investor_name ?? 'All Investors'}</strong>
            {data?.scope.vehicle_registration && (
              <>
                {' '}→ <strong className="text-gray-800 dark:text-gray-200">{data.scope.vehicle_registration}</strong>
                {data.scope.vehicle_model ? ` · ${data.scope.vehicle_model}` : ''}
              </>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {overdraft?.available && overdraft.eligible_results.length > 0 && (
            <button
              type="button"
              onClick={() => {
                const first = overdraft.eligible_results[0];
                onOverdraftRefill(first.result_id, first.remaining_profit, overdraft.overdraft_amount);
              }}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 text-[11px] font-bold text-amber-900 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200 cursor-pointer"
            >
              <Wallet className="h-3.5 w-3.5" />
              Apply Profit to Overdraft ({formatINR(overdraft.overdraft_amount)})
            </button>
          )}
          <button
            type="button"
            disabled={!data || rows.length === 0}
            onClick={() => setPrintOpen(true)}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#18181b] px-3 text-[11px] font-bold text-white disabled:opacity-40 dark:bg-white dark:text-black cursor-pointer"
          >
            <Printer className="h-3.5 w-3.5" />
            Print / Save PDF
          </button>
          <button
            type="button"
            onClick={handleReset}
            className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-[11px] font-semibold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200 cursor-pointer"
          >
            <RotateCcw className="h-3 w-3" />
            Reset
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      <PageKpiRow
        items={kpiItems}
        status={ledgerQuery.isLoading ? 'loading' : ledgerQuery.isError ? 'unavailable' : 'ready'}
      />

      {/* Dynamic Scope & Filter Bar */}
      <section
        aria-label="Ledger filters"
        className="rounded-2xl border border-[#e5ddd4] bg-white p-3 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900/90 space-y-2.5"
      >
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <label className="flex flex-col gap-1 text-[10px] font-bold uppercase tracking-wide text-gray-500">
            <span>Investor</span>
            <select
              aria-label="Filter by Investor"
              value={investorId}
              onChange={(e) => handleInvestorChange(e.target.value)}
              className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-semibold text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            >
              <option value="all">All Investors &amp; Company Stock</option>
              <option value="company">Company Stock (No Investor)</option>
              {investors.map((inv) => (
                <option key={inv.id} value={inv.id}>
                  {inv.name}{inv.is_active ? '' : ' (Inactive)'}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-[10px] font-bold uppercase tracking-wide text-gray-500">
            <span>Vehicle ({vehicles.length})</span>
            <select
              aria-label="Filter by Vehicle"
              value={vehicleId}
              onChange={(e) => { setVehicleId(e.target.value); setPage(1); }}
              className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-semibold text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            >
              <option value="">All Scoped Vehicles</option>
              {vehicles.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.registration} · {v.model} ({v.status})
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-[10px] font-bold uppercase tracking-wide text-gray-500">
            <span>Branch</span>
            <select
              aria-label="Filter by Branch"
              value={branchId}
              onChange={(e) => { setBranchId(e.target.value); setVehicleId(''); setPage(1); }}
              className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-semibold text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            >
              <option value="">All Authorized Branches</option>
              {branches.map((b) => (
                <option key={b.id} value={b.id}>{b.name}</option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-[10px] font-bold uppercase tracking-wide text-gray-500">
            <span>Category</span>
            <select
              aria-label="Filter by Category"
              value={category}
              onChange={(e) => { setCategory(e.target.value as NonNullable<InvestorVehicleLedgerParams['category']>); setPage(1); }}
              className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-semibold text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            >
              <option value="all">All Categories</option>
              <option value="fund_capital">Fund &amp; Capital</option>
              <option value="purchase">Purchases</option>
              <option value="expense">Vehicle Expenses</option>
              <option value="sale_receipt">Sales &amp; Receipts</option>
              <option value="profit_interim">Profit &amp; Interim</option>
              <option value="refund_reversal">Refunds &amp; Reversals</option>
            </select>
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[200px] flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => { setSearch(e.target.value); setPage(1); }}
              placeholder="Search registration, model, description, reference..."
              aria-label="Search ledger entries"
              className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white pl-8 pr-3 text-xs outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            />
          </div>

          <input
            type="date"
            aria-label="From date"
            value={fromDate}
            onChange={(e) => { setFromDate(e.target.value); setPage(1); }}
            className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
          />
          <input
            type="date"
            aria-label="To date"
            value={toDate}
            onChange={(e) => { setToDate(e.target.value); setPage(1); }}
            className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
          />

          <div className="inline-flex rounded-lg border border-[#e2d8ce] bg-[#faf8f5] p-0.5 dark:border-zinc-700 dark:bg-zinc-950" role="group" aria-label="Filter by direction">
            {([
              { id: 'all', label: 'All' },
              { id: 'inflow', label: 'Inflow' },
              { id: 'outflow', label: 'Outflow' },
            ] as const).map((opt) => (
              <button
                key={opt.id}
                type="button"
                aria-pressed={direction === opt.id}
                onClick={() => { setDirection(opt.id); setPage(1); }}
                className={`rounded-md px-2.5 py-1 text-[11px] font-bold transition cursor-pointer ${
                  direction === opt.id
                    ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                    : 'text-gray-600 hover:text-gray-900 dark:text-gray-300'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        {/* Cascading Investor Vehicles Quick Chips */}
        {investorId !== 'all' && vehicles.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-[#f0eae4] pt-2 dark:border-zinc-800">
            <span className="text-[10px] font-bold uppercase tracking-wide text-gray-400 mr-1">
              Vehicles:
            </span>
            <button
              type="button"
              onClick={() => { setVehicleId(''); setPage(1); }}
              className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold transition cursor-pointer ${
                !vehicleId
                  ? 'border-[#18181b] bg-[#18181b] text-white dark:border-white dark:bg-white dark:text-black'
                  : 'border-[#e2d8ce] bg-white text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200'
              }`}
            >
              All ({vehicles.length})
            </button>
            {vehicles.map((v) => (
              <button
                key={v.id}
                type="button"
                onClick={() => { setVehicleId(v.id); setPage(1); }}
                className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold transition cursor-pointer ${
                  vehicleId === v.id
                    ? 'border-[var(--theme-primary)] bg-[var(--theme-primary)] text-white'
                    : 'border-[#e2d8ce] bg-white text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200'
                }`}
              >
                {v.registration} · {v.status.replace('_', ' ')}
              </button>
            ))}
          </div>
        )}
      </section>

      {/* Error State */}
      {ledgerQuery.isError && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          {ledgerQuery.error instanceof Error ? ledgerQuery.error.message : 'Unable to load Investor Ledger.'}
        </div>
      )}

      {/* Unified Ledger Table */}
      <LockedTableShell
        footer={data && data.total_pages > 1 ? (
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="text-[11px] text-gray-500">
              Page {data.page} of {data.total_pages} · {data.count} entries
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={data.page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] px-2.5 font-semibold disabled:opacity-40 dark:border-zinc-700 cursor-pointer"
              >
                <ChevronLeft className="h-3.5 w-3.5" /> Previous
              </button>
              <button
                type="button"
                disabled={data.page >= data.total_pages}
                onClick={() => setPage((p) => Math.min(data.total_pages, p + 1))}
                className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] px-2.5 font-semibold disabled:opacity-40 dark:border-zinc-700 cursor-pointer"
              >
                Next <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        ) : undefined}
      >
        <table className="w-full border-collapse text-left text-xs">
          <thead className={LOCKED_TABLE_THEAD_CLASS}>
            <tr>
              <th className="px-3 py-2">Date</th>
              <th className="px-3 py-2">Type</th>
              <th className="px-3 py-2">Investor &amp; Vehicle</th>
              <th className="px-3 py-2">Description / Account</th>
              <th className="px-3 py-2 text-right">Inflow</th>
              <th className="px-3 py-2 text-right">Outflow</th>
              <th className="px-3 py-2 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className={LOCKED_TABLE_TBODY_CLASS}>
            {ledgerQuery.isLoading ? (
              <tr>
                <td colSpan={7} className="px-3 py-8 text-center text-gray-500">
                  Loading ledger entries…
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-3 py-8 text-center text-gray-500">
                  No ledger entries match the current filters.
                </td>
              </tr>
            ) : (
              rows.map((row) => (
                <tr key={row.id} className="hover:bg-[var(--theme-primary-subtle)] align-top">
                  <td className="whitespace-nowrap px-3 py-2.5 text-[11px] text-gray-600 dark:text-gray-300">
                    {formatDateTime(row.effective_at)}
                    <div className="text-[10px] text-gray-400">{row.branch_name}</div>
                  </td>
                  <td className="px-3 py-2.5">
                    <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-bold ${categoryBadgeClass(row.category)}`}>
                      {row.direction === 'inflow'
                        ? <ArrowDownLeft className="h-2.5 w-2.5" />
                        : <ArrowUpRight className="h-2.5 w-2.5" />}
                      {row.category_label}
                    </span>
                    {row.is_commitment_only && (
                      <div className="mt-0.5 text-[9px] font-semibold uppercase tracking-wide text-amber-600 dark:text-amber-400">
                        Not yet paid
                      </div>
                    )}
                    {row.is_non_cash && (
                      <div className="mt-0.5 text-[9px] font-semibold uppercase tracking-wide text-indigo-600 dark:text-indigo-400">
                        Non-cash
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="font-bold text-gray-900 dark:text-white">{row.investor_name}</div>
                    {row.vehicle_id && row.vehicle_registration ? (
                      <button
                        type="button"
                        onClick={() => onOpenVehicleWorkspace(row.vehicle_id!)}
                        className="mt-0.5 text-[11px] font-semibold text-[var(--theme-primary)] hover:underline cursor-pointer"
                      >
                        {row.vehicle_registration} · {row.vehicle_model}
                      </button>
                    ) : (
                      <div className="mt-0.5 text-[10px] text-gray-400">Ref: {row.reference}</div>
                    )}
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="font-medium text-gray-800 dark:text-gray-200">{row.description}</div>
                    <div className="mt-0.5 text-[10px] text-gray-500">
                      {row.account_label}{row.reference && row.reference !== '—' ? ` · ${row.reference}` : ''}
                    </div>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right font-extrabold tabular-nums text-emerald-700 dark:text-emerald-400">
                    {Number(row.inflow) > 0 ? formatINR(row.inflow) : '—'}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right font-extrabold tabular-nums text-rose-700 dark:text-rose-400">
                    {Number(row.outflow) > 0 ? formatINR(row.outflow) : '—'}
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    {row.available_actions.length > 0 ? (
                      <div className="flex max-w-[280px] flex-wrap justify-end gap-1 ml-auto">
                        {row.available_actions.map((act) => (
                          <button
                            key={act.key}
                            type="button"
                            disabled={!act.enabled}
                            title={act.reason ?? act.label}
                            onClick={() => onRowAction(row, act)}
                            className={actionButtonClass(act.key, act.enabled)}
                          >
                            {act.label}
                          </button>
                        ))}
                      </div>
                    ) : (
                      <span className="text-[10px] text-gray-400">—</span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
          {summary && rows.length > 0 && (
            <tfoot className="border-t-2 border-[#e2d8ce] bg-[#faf8f5] dark:border-zinc-700 dark:bg-zinc-900">
              <tr>
                <td colSpan={4} className="px-3 py-2 text-[11px] font-extrabold text-gray-800 dark:text-gray-200">
                  Cash Totals (filtered · excludes non-cash &amp; unpaid commitments)
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right text-xs font-extrabold tabular-nums text-emerald-700 dark:text-emerald-400">
                  {formatINR(summary.total_inflow)}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right text-xs font-extrabold tabular-nums text-rose-700 dark:text-rose-400">
                  {formatINR(summary.total_outflow)}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right text-[11px] font-bold text-gray-600 dark:text-gray-300">
                  Net: {formatINR(summary.net_flow)}
                </td>
              </tr>
            </tfoot>
          )}
        </table>
      </LockedTableShell>

      {printOpen && printSpec && (
        <FormalPrintModal
          spec={printSpec}
          csvFilename={`investor-ledger-${investorId}${vehicleId ? `-${vehicleId}` : ''}.csv`}
          onClose={() => setPrintOpen(false)}
        />
      )}
    </div>
  );
};
