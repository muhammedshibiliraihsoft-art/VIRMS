import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  CarFront,
  FileSpreadsheet,
  Printer,
  ShieldCheck,
  Wrench,
  X,
} from 'lucide-react';
import { garageApi } from '../../api/garageApi';
import { phase5Api } from '../../api/phase5Api';
import { downloadTenantReportXlsx, fetchTenantReport } from '../../api/reportsApi';
import type { LiveReportResponse } from '../../api/reportsApi';
import { FormalPrintModal } from './FormalPrintModal';
import type { FormalDocumentSpec } from '../../utils/formalPrint';
import { formatDate, money } from './ownerPortalPrimitives';

export const OwnerVehicleDetailModal: React.FC<{
  companyId: string;
  vehicleId: string;
  vehicleTitle?: string;
  expectedSellingPrice?: string | null;
  isSold?: boolean;
  onClose: () => void;
}> = ({ companyId, vehicleId, vehicleTitle, expectedSellingPrice, isSold, onClose }) => {
  const posQuery = useQuery({
    queryKey: ['owner-portal', 'vehicle-position', companyId, vehicleId],
    queryFn: ({ signal }) => phase5Api.vehicleFinancialPosition(companyId, vehicleId, signal),
    enabled: Boolean(companyId && vehicleId),
    retry: false,
  });

  const pos = posQuery.data;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label={`Vehicle Financial Position · ${vehicleTitle ?? vehicleId}`}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-xl flex-col overflow-y-auto border-l border-black/10 bg-slate-50 p-4 sm:p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950 gap-3">
        <div className="flex items-start justify-between gap-3 border-b border-black/5 pb-3 dark:border-zinc-800">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[10px] font-bold uppercase tracking-widest text-blue-600 dark:text-blue-400">
                Stock Vehicle Position
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[9px] font-bold uppercase text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
                <ShieldCheck className="h-3 w-3" /> Read-Only
              </span>
            </div>
            <h2 className="mt-0.5 truncate text-lg font-extrabold text-gray-950 dark:text-white">
              {vehicleTitle || 'Vehicle Details'}
            </h2>
            {pos && (
              <p className="text-[11px] text-gray-500 dark:text-gray-400">
                Status: {pos.status.replaceAll('_', ' ')}
                {pos.investor_share_percentage_snapshot
                  ? ` · Investor Share Rule: ${Number(pos.investor_share_percentage_snapshot)}%`
                  : ''}
              </p>
            )}
            {!isSold && expectedSellingPrice && (!pos || pos.status === 'NOT_SOLD' || !pos.sale_price) && (
              <div className="pt-1">
                <span className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[10px] font-semibold text-indigo-800 dark:border-indigo-800/70 dark:bg-indigo-950/50 dark:text-indigo-200">
                  Asking Price · <span className="font-extrabold tabular-nums">{money(expectedSellingPrice)}</span>
                </span>
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close vehicle detail"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-black/5 text-gray-700 hover:bg-black/10 dark:bg-white/10 dark:text-gray-200 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {posQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading vehicle financial position…</p>
        ) : posQuery.isError || !pos ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">
            Could not load vehicle financial position.
          </p>
        ) : (
          <div className="space-y-3">
            <section className="grid grid-cols-2 gap-2">
              <div className="virms-glass-card rounded-xl p-3">
                <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Purchase Cost</p>
                <p className="text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                  {money(pos.purchase_cost)}
                </p>
              </div>
              <div className="virms-glass-card rounded-xl p-3">
                <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Vehicle Expenses</p>
                <p className="text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                  {money(pos.vehicle_expense_cost)}
                </p>
              </div>
              <div className="virms-glass-card rounded-xl p-3">
                <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Investor Fund Used</p>
                <p className="text-sm font-extrabold tabular-nums text-blue-700 dark:text-blue-300 mt-0.5">
                  {money(pos.investor_fund_cost)}
                </p>
              </div>
              <div className="virms-glass-card rounded-xl p-3">
                <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Running Capital Used</p>
                <p className="text-sm font-extrabold tabular-nums text-amber-700 dark:text-amber-300 mt-0.5">
                  {money(pos.running_capital_cost)}
                </p>
              </div>
            </section>

            <section className="virms-glass-card rounded-2xl p-3.5 space-y-2">
              <div className="flex items-center gap-2 text-xs font-extrabold text-gray-950 dark:text-white">
                <CarFront className="h-4 w-4 text-blue-600 dark:text-blue-400" />
                <span>Sale &amp; Buyer Collection</span>
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">Total Consolidated Cost</p>
                  <p className="font-bold tabular-nums text-gray-950 dark:text-white">{money(pos.total_vehicle_cost)}</p>
                </div>
                <div>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">Agreed Sale Price</p>
                  <p className="font-bold tabular-nums text-gray-950 dark:text-white">{money(pos.sale_price)}</p>
                </div>
                <div>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">Net Collected</p>
                  <p className="font-bold tabular-nums text-emerald-700 dark:text-emerald-300">{money(pos.actual_net_collection)}</p>
                </div>
                <div>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">Buyer Receivable</p>
                  <p className="font-bold tabular-nums text-rose-700 dark:text-rose-300">{money(pos.buyer_receivable)}</p>
                </div>
                {pos.buyer_refund_payable && Number(pos.buyer_refund_payable) > 0 && (
                  <div>
                    <p className="text-[10px] text-rose-600 dark:text-rose-400">Buyer Refund Payable</p>
                    <p className="font-extrabold tabular-nums text-rose-700 dark:text-rose-300">{money(pos.buyer_refund_payable)}</p>
                  </div>
                )}
                {pos.post_settlement_company_cost && Number(pos.post_settlement_company_cost) > 0 && (
                  <div>
                    <p className="text-[10px] text-gray-500 dark:text-gray-400">Post-Settlement Co. Cost</p>
                    <p className="font-bold tabular-nums text-amber-700 dark:text-amber-300">{money(pos.post_settlement_company_cost)}</p>
                  </div>
                )}
              </div>
            </section>

            {pos.confirmed_result && (
              <section className="virms-glass-card rounded-2xl p-3.5 space-y-2">
                <p className="text-xs font-extrabold text-gray-950 dark:text-white">
                  Confirmed Deal Result ({pos.confirmed_result.result_kind})
                </p>
                <div className="grid grid-cols-3 gap-2 text-xs">
                  <div>
                    <p className="text-[10px] text-gray-500 dark:text-gray-400">Total Result</p>
                    <p className="font-extrabold tabular-nums text-gray-950 dark:text-white">
                      {money(pos.confirmed_result.result_amount)}
                    </p>
                  </div>
                  <div>
                    <p className="text-[10px] text-gray-500 dark:text-gray-400">Investor Share</p>
                    <p className="font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300">
                      {money(pos.confirmed_result.investor_share_amount)}
                    </p>
                  </div>
                  <div>
                    <p className="text-[10px] text-gray-500 dark:text-gray-400">Company Share</p>
                    <p className="font-extrabold tabular-nums text-blue-700 dark:text-blue-300">
                      {money(pos.confirmed_result.company_share_amount)}
                    </p>
                  </div>
                </div>
              </section>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export const OwnerGarageJobDetailModal: React.FC<{
  companyId: string;
  jobId: string;
  onClose: () => void;
}> = ({ companyId, jobId, onClose }) => {
  const jobQuery = useQuery({
    queryKey: ['owner-portal', 'garage-job-detail', companyId, jobId],
    queryFn: ({ signal }) => garageApi.job(companyId, jobId, signal),
    enabled: Boolean(companyId && jobId),
    retry: false,
  });

  const workQuery = useQuery({
    queryKey: ['owner-portal', 'garage-job-work', companyId, jobId],
    queryFn: ({ signal }) => garageApi.work(companyId, jobId, 1, signal),
    enabled: Boolean(companyId && jobId),
    retry: false,
  });

  const costsQuery = useQuery({
    queryKey: ['owner-portal', 'garage-job-costs', companyId, jobId],
    queryFn: ({ signal }) => garageApi.customerCosts(companyId, jobId, 1, signal),
    enabled: Boolean(companyId && jobId && jobQuery.data?.context === 'EXTERNAL_CUSTOMER'),
    retry: false,
  });

  const receiptsQuery = useQuery({
    queryKey: ['owner-portal', 'garage-job-receipts', companyId, jobId],
    queryFn: ({ signal }) => garageApi.receipts(companyId, jobId, 1, signal),
    enabled: Boolean(companyId && jobId && jobQuery.data?.context === 'EXTERNAL_CUSTOMER'),
    retry: false,
  });

  const job = jobQuery.data;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label={`Garage Job · ${job?.vehicle_registration ?? jobId}`}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-xl flex-col overflow-y-auto border-l border-black/10 bg-slate-50 p-4 sm:p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950 gap-3">
        <div className="flex items-start justify-between gap-3 border-b border-black/5 pb-3 dark:border-zinc-800">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              <span className="text-[10px] font-bold uppercase tracking-widest text-indigo-600 dark:text-indigo-400">
                Garage Job Detail
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[9px] font-bold uppercase text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
                <ShieldCheck className="h-3 w-3" /> Read-Only
              </span>
            </div>
            <h2 className="mt-0.5 truncate text-lg font-extrabold text-gray-950 dark:text-white">
              {job ? `${job.vehicle_registration} · ${job.vehicle_model}` : 'Loading job…'}
            </h2>
            {job && (
              <p className="text-[11px] text-gray-500 dark:text-gray-400">
                {job.context === 'EXTERNAL_CUSTOMER' ? `Customer: ${job.contact_name || '—'}` : 'Stock Vehicle'} · {job.branch_name} · {job.status}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close garage job"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-black/5 text-gray-700 hover:bg-black/10 dark:bg-white/10 dark:text-gray-200 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {jobQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading job details…</p>
        ) : jobQuery.isError || !job ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">Could not load garage job details.</p>
        ) : (
          <div className="space-y-3">
            {job.context === 'EXTERNAL_CUSTOMER' && (
              <section className="grid grid-cols-3 gap-2">
                <div className="virms-glass-card rounded-xl p-3">
                  <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Billed</p>
                  <p className="text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                    {money(job.customer_charge)}
                  </p>
                </div>
                <div className="virms-glass-card rounded-xl p-3">
                  <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Received</p>
                  <p className="text-sm font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300 mt-0.5">
                    {money(job.received)}
                  </p>
                </div>
                <div className="virms-glass-card rounded-xl p-3">
                  <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Customer Due</p>
                  <p className="text-sm font-extrabold tabular-nums text-amber-700 dark:text-amber-300 mt-0.5">
                    {money(job.outstanding)}
                  </p>
                </div>
              </section>
            )}

            <section className="virms-glass-card rounded-2xl p-3.5 space-y-2">
              <div className="flex items-center gap-2 text-xs font-extrabold text-gray-950 dark:text-white">
                <Wrench className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
                <span>Work Log ({workQuery.data?.count ?? 0})</span>
              </div>
              {!(workQuery.data?.results.length) ? (
                <p className="text-xs text-gray-500">No work entries logged.</p>
              ) : (
                <ul className="space-y-1.5">
                  {workQuery.data.results.map((w) => (
                    <li key={w.id} className="virms-glass-subcard rounded-lg px-3 py-2 text-xs">
                      <p className="font-semibold text-gray-900 dark:text-white">{w.description}</p>
                      <p className="text-[10px] text-gray-500 dark:text-gray-400">{formatDate(w.created_at)}</p>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {job.context === 'EXTERNAL_CUSTOMER' && (
              <section className="virms-glass-card rounded-2xl p-3.5 space-y-2">
                <p className="text-xs font-extrabold text-gray-950 dark:text-white">
                  Direct Costs ({costsQuery.data?.count ?? 0}) &amp; Receipts ({receiptsQuery.data?.count ?? 0})
                </p>
                {costsQuery.data?.results.map((c) => (
                  <div key={c.id} className="virms-glass-subcard rounded-lg px-3 py-2 flex items-center justify-between gap-2 text-xs">
                    <div className="min-w-0">
                      <p className="truncate font-semibold text-gray-900 dark:text-white">{c.description}</p>
                      <p className="text-[10px] text-gray-500 dark:text-gray-400">
                        Paid: {money(c.paid)} · Payable: {money(c.payable)}
                      </p>
                    </div>
                    <strong className="shrink-0 tabular-nums">{money(c.amount)}</strong>
                  </div>
                ))}
                {receiptsQuery.data?.results.map((r) => (
                  <div key={r.id} className="virms-glass-subcard rounded-lg px-3 py-2 flex items-center justify-between gap-2 text-xs">
                    <div className="min-w-0">
                      <p className="truncate font-semibold text-emerald-700 dark:text-emerald-300">
                        Receipt · {r.reference || '—'}
                      </p>
                      <p className="text-[10px] text-gray-500 dark:text-gray-400">{formatDate(r.effective_at)}</p>
                    </div>
                    <strong className="shrink-0 tabular-nums text-emerald-700 dark:text-emerald-300">+{money(r.amount)}</strong>
                  </div>
                ))}
              </section>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

const REPORT_CATALOG: Array<{
  key: string;
  label: string;
  pool: 'company' | 'investor';
  description: string;
}> = [
  { key: 'Company Consolidated', label: 'Company Consolidated', pool: 'company', description: 'Branch & Company combined financial results' },
  { key: 'Company Result', label: 'Company Result', pool: 'company', description: 'Operating cash flow & P&L components' },
  { key: 'Garage-wise', label: 'Garage-wise Performance', pool: 'company', description: 'Jobs, receipts & costs by Branch' },
  { key: 'Company Expenses', label: 'Company Expenses', pool: 'company', description: 'Operational expense register' },
  { key: 'Running Capital', label: 'Running Capital Ledger', pool: 'company', description: 'Vehicle-linked Company capital & recoveries' },
  { key: 'Owner Distribution', label: 'Owner Distribution', pool: 'company', description: 'Confirmed periods & Owner payout split' },
  { key: 'Garage Jobs', label: 'Garage Jobs', pool: 'company', description: 'Customer work orders, charges & receipts' },
  { key: 'Customer Garage Receivables', label: 'Customer Garage Receivables', pool: 'company', description: 'Unpaid customer repair invoices' },
  { key: 'Inventory Current Stock', label: 'Inventory Current Stock', pool: 'company', description: 'FIFO quantities & valuations' },
  { key: 'Inventory Purchases', label: 'Inventory Purchases', pool: 'company', description: 'Stock-in purchase history' },
  { key: 'Inventory Issues', label: 'Inventory Issues', pool: 'company', description: 'Parts issued to vehicles & jobs' },
  { key: 'Product Margin', label: 'Product Margin Analysis', pool: 'company', description: 'Realized parts markup & margin' },
  { key: 'Investor Fund Report', label: 'Investor Fund Report', pool: 'investor', description: 'Per-investor capital, deployed & available' },
  { key: 'Investor Fund Utilization', label: 'Investor Fund Utilization', pool: 'investor', description: 'Detailed credit & vehicle utilization' },
  { key: 'Investor Income & Expense', label: 'Investor Income & Expense', pool: 'investor', description: 'Chronological register by Investor' },
  { key: 'Vehicle Cost', label: 'Vehicle Cost Ledger', pool: 'investor', description: 'Purchase & modification expense breakdown' },
  { key: 'Sales', label: 'Vehicle Sales Register', pool: 'investor', description: 'Stock vehicle sales & price corrections' },
  { key: 'Buyer Receivables', label: 'Buyer Receivables Aging', pool: 'investor', description: 'Outstanding balances on vehicle sales' },
];

export const OwnerReportsDrawer: React.FC<{
  companyId: string;
  companyName: string;
  branchId?: string;
  initialPool?: 'company' | 'investor';
  onClose: () => void;
}> = ({ companyId, companyName, branchId, initialPool = 'company', onClose }) => {
  const [poolFilter, setPoolFilter] = useState<'company' | 'investor'>(initialPool);
  const [selectedReportKey, setSelectedReportKey] = useState<string>(
    initialPool === 'investor' ? 'Investor Fund Report' : 'Company Consolidated',
  );
  const [printOpen, setPrintOpen] = useState(false);
  const [printLoading, setPrintLoading] = useState(false);
  const [printError, setPrintError] = useState<string | null>(null);
  const [printSpec, setPrintSpec] = useState<FormalDocumentSpec | null>(null);

  const buildReportSpec = (payload: LiveReportResponse): FormalDocumentSpec => ({
    companyName,
    title: payload.name,
    subtitle: payload.description,
    documentCode: `RPT-${selectedReportKey.slice(0, 6).toUpperCase()}`,
    orientation: 'landscape',
    metadata: payload.summary.slice(0, 4).map((s) => ({ label: s.label, value: s.value })),
    sections:
      payload.sections && payload.sections.length > 0
        ? payload.sections.map((sec) => ({
            title: sec.title,
            subtitle: sec.subtitle,
            columns: sec.columns,
            rows: sec.rows,
            totals: sec.totals ?? null,
          }))
        : [
            {
              title: payload.name,
              columns: payload.columns,
              rows: payload.rows,
              totals: payload.totals ?? null,
            },
          ],
    signatures: ['Owner / Director'],
  });

  const handleOpenPrint = async () => {
    setPrintError(null);
    setPrintLoading(true);
    try {
      const full = await fetchTenantReport({
        companyId,
        reportKey: selectedReportKey,
        branchId,
        exportAll: true,
      });
      setPrintSpec(buildReportSpec(full));
      setPrintOpen(true);
    } catch (err) {
      setPrintError(err instanceof Error ? err.message : 'Could not load full report for printing.');
    } finally {
      setPrintLoading(false);
    }
  };

  const visibleReports = useMemo(
    () => REPORT_CATALOG.filter((item) => item.pool === poolFilter),
    [poolFilter],
  );

  const reportQuery = useQuery({
    queryKey: ['owner-portal', 'report-viewer', companyId, selectedReportKey, branchId ?? 'all'],
    queryFn: ({ signal }) =>
      fetchTenantReport(
        {
          companyId,
          reportKey: selectedReportKey,
          branchId,
          page: 1,
          pageSize: 30,
        },
        signal,
      ),
    enabled: Boolean(companyId && selectedReportKey),
    retry: false,
  });

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label="Owner Read-Only Reports"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-4xl flex-col overflow-y-auto border-l border-black/10 bg-slate-50 p-4 sm:p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950 gap-3">
        <div className="flex items-start justify-between gap-3 border-b border-black/5 pb-3 dark:border-zinc-800">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              <span className="text-[10px] font-bold uppercase tracking-widest text-blue-600 dark:text-blue-400">
                Read-Only Reports Directory
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[9px] font-bold uppercase text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
                <ShieldCheck className="h-3 w-3" /> Read-Only
              </span>
            </div>
            <h2 className="mt-0.5 truncate text-lg font-extrabold text-gray-950 dark:text-white">
              {reportQuery.data?.name ?? selectedReportKey}
            </h2>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => void downloadTenantReportXlsx({ companyId, reportKey: selectedReportKey, branchId, exportAll: true })}
              className="virms-glass-pill inline-flex h-8 items-center gap-1 rounded-full px-3 text-[11px] font-bold text-gray-700 dark:text-gray-200 cursor-pointer"
            >
              <FileSpreadsheet className="h-3.5 w-3.5" /> Excel
            </button>
            {reportQuery.data && (
              <button
                type="button"
                disabled={printLoading}
                onClick={() => void handleOpenPrint()}
                className="virms-glass-pill inline-flex h-8 items-center gap-1 rounded-full px-3 text-[11px] font-bold text-gray-700 dark:text-gray-200 cursor-pointer disabled:opacity-50"
              >
                <Printer className="h-3.5 w-3.5" /> {printLoading ? 'Preparing…' : 'Print'}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close reports drawer"
              className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-black/5 text-gray-700 hover:bg-black/10 dark:bg-white/10 dark:text-gray-200 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Pool Switcher inside Reports */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-full bg-black/5 p-0.5 dark:bg-white/10">
            {(['company', 'investor'] as const).map((pool) => (
              <button
                key={pool}
                type="button"
                onClick={() => {
                  setPoolFilter(pool);
                  setSelectedReportKey(pool === 'investor' ? 'Investor Fund Report' : 'Company Consolidated');
                }}
                className={`rounded-full px-3 py-1 text-xs font-bold cursor-pointer transition ${
                  poolFilter === pool ? 'bg-blue-600 text-white' : 'text-gray-700 dark:text-gray-300'
                }`}
              >
                {pool === 'company' ? 'Company Reports' : 'Investor Pool Reports'}
              </button>
            ))}
          </div>
        </div>

        {/* Report Selector Pills */}
        <div className="flex flex-wrap gap-1.5">
          {visibleReports.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => setSelectedReportKey(item.key)}
              className={`rounded-full px-3 py-1 text-[11px] font-bold cursor-pointer transition ${
                selectedReportKey === item.key
                  ? 'bg-emerald-600 text-white'
                  : 'virms-glass-subcard text-gray-700 dark:text-gray-200'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        {/* Live Report Preview */}
        {reportQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading report…</p>
        ) : reportQuery.isError || !reportQuery.data ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">Could not load report data.</p>
        ) : (
          <div className="space-y-3">
            {reportQuery.data.summary.length > 0 && (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {reportQuery.data.summary.map((s) => (
                  <div key={s.label} className="virms-glass-card rounded-xl p-2.5">
                    <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">{s.label}</p>
                    <p className="truncate text-xs sm:text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                      {s.value}
                    </p>
                  </div>
                ))}
              </div>
            )}

            <div className="virms-glass-card rounded-2xl p-3 overflow-x-auto">
              {reportQuery.data.rows.length === 0 ? (
                <p className="text-xs text-gray-500">No rows in this report for the selected scope.</p>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-black/10 dark:border-white/10">
                      {reportQuery.data.columns.map((col) => (
                        <th key={col.key} className="py-2 px-2 font-bold text-[10px] uppercase text-gray-500 dark:text-gray-400 whitespace-nowrap">
                          {col.label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {reportQuery.data.rows.slice(0, 30).map((row, rIdx) => (
                      <tr key={rIdx} className="border-b border-black/5 dark:border-white/5 last:border-0">
                        {reportQuery.data.columns.map((col) => (
                          <td key={col.key} className="py-2 px-2 tabular-nums whitespace-nowrap text-gray-900 dark:text-gray-100">
                            {row[col.key] !== null && row[col.key] !== undefined ? String(row[col.key]) : '—'}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        )}

        {printError && (
          <p className="text-xs font-medium text-rose-700 dark:text-rose-300" role="alert">
            {printError}
          </p>
        )}

        {printOpen && printSpec && (
          <FormalPrintModal
            spec={printSpec}
            csvFilename={selectedReportKey.toLowerCase().replace(/[^a-z0-9]+/g, '-')}
            onClose={() => {
              setPrintOpen(false);
              setPrintSpec(null);
            }}
          />
        )}
      </div>
    </div>
  );
};
