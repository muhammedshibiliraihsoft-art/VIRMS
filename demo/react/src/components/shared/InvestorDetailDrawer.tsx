import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Printer, X } from 'lucide-react';
import { phase5Api, type Phase5Investor } from '../../api/phase5Api';
import { queryKeys } from '../../api/queryKeys';
import { ProfitCalendarSettings } from './Phase5WorkspaceView';
import { FormalPrintModal } from './FormalPrintModal';
import type { FormalDocumentSpec } from '../../utils/formalPrint';

function money(value: string | number | null | undefined) {
  const num = Number(value ?? 0);
  return `₹${num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function InvestorDetailDrawer(props: {
  companyId: string;
  userId: string;
  investor: Phase5Investor;
  investmentOn: boolean;
  companyAccountant: boolean;
  canProfileWrite: boolean;
  canFundWrite: boolean;
  onClose: () => void;
  onEditInvestor: (investor: Phase5Investor) => void;
  onShareAgreement: (investor: Phase5Investor) => void;
  onReturnPrincipal: (investorId: string) => void;
  onOpenInterim?: (investorId: string) => void;
}) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<'overview' | 'share' | 'interim' | 'portal'>('overview');
  const [portalLoginId, setPortalLoginId] = useState('');
  const [revokeReason, setRevokeReason] = useState('');
  const [printOpen, setPrintOpen] = useState(false);

  const profileQuery = useQuery({
    queryKey: queryKeys.phase5.investorDetail(props.userId, props.companyId, props.investor.id),
    queryFn: ({ signal }) => phase5Api.investor(props.companyId, props.investor.id, signal),
    enabled: Boolean(props.companyId && props.investor.id),
  });

  const summaryQuery = useQuery({
    queryKey: queryKeys.phase5.fundSummary(props.userId, props.companyId, undefined, props.investor.id),
    queryFn: ({ signal }) => phase5Api.fundSummary(props.companyId, { investorId: props.investor.id }, signal),
    enabled: Boolean(props.companyId && props.investor.id),
  });

  const agreementsQuery = useQuery({
    queryKey: queryKeys.phase5.investorAgreements(props.userId, props.companyId, props.investor.id),
    queryFn: ({ signal }) => phase5Api.profitShareAgreements(props.companyId, props.investor.id, signal),
    enabled: Boolean(props.companyId && props.investor.id && props.companyAccountant),
    retry: false,
  });

  const interimQuery = useQuery({
    queryKey: queryKeys.phase5.interimOverview(props.userId, props.companyId, undefined, props.investor.id),
    queryFn: ({ signal }) => phase5Api.interimOverview(props.companyId, { investorId: props.investor.id }, signal),
    enabled: Boolean(props.companyId && props.investor.id),
    retry: false,
  });

  const interimConfigsQuery = useQuery({
    queryKey: queryKeys.phase5.investorInterimConfigurations(props.userId, props.companyId, props.investor.id),
    queryFn: ({ signal }) => phase5Api.interimConfigurations(props.companyId, props.investor.id, 1, signal),
    enabled: Boolean(props.companyId && props.investor.id),
    retry: false,
  });

  const portalKey = queryKeys.phase5.investorPortalBinding(props.userId, props.companyId, props.investor.id);
  const portalQuery = useQuery({
    queryKey: portalKey,
    queryFn: ({ signal }) => phase5Api.investorPortalBinding(props.companyId, props.investor.id, signal),
    enabled: Boolean(props.companyId && props.investor.id && props.companyAccountant),
    retry: false,
  });

  const periodsQuery = useQuery({
    queryKey: queryKeys.phase5.investorProfitPeriodProjection(props.userId, props.companyId, props.investor.id),
    queryFn: ({ signal }) => phase5Api.investorProfitPeriodProjection(props.companyId, props.investor.id, signal),
    enabled: Boolean(props.companyId && props.investor.id && props.companyAccountant),
    retry: false,
  });

  const exitsQuery = useQuery({
    queryKey: queryKeys.phase5.investorExitRequests(props.userId, props.companyId, props.investor.id),
    queryFn: ({ signal }) => phase5Api.investorExitRequests(props.companyId, props.investor.id, signal),
    enabled: Boolean(props.companyId && props.investor.id && props.companyAccountant),
    retry: false,
  });

  const bindMutation = useMutation({
    mutationFn: () => phase5Api.bindInvestorPortalAccount(props.companyId, props.userId, props.investor.id, portalLoginId.trim()),
    onSuccess: async () => {
      setPortalLoginId('');
      await queryClient.invalidateQueries({ queryKey: portalKey });
    },
  });

  const revokeMutation = useMutation({
    mutationFn: () => {
      if (!portalQuery.data) throw new Error('No active Portal binding.');
      return phase5Api.revokeInvestorPortalBinding(props.companyId, props.userId, portalQuery.data.id, revokeReason.trim());
    },
    onSuccess: async () => {
      setRevokeReason('');
      await queryClient.invalidateQueries({ queryKey: portalKey });
    },
  });

  const profile = profileQuery.data ?? props.investor;
  const summary = summaryQuery.data;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label={`Investor Details · ${profile.name}`}
    >
      <div className="flex h-full w-full max-w-2xl flex-col overflow-y-auto border-l border-[#e5ddd4] bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950">
        <div className="flex items-start justify-between gap-3 border-b border-[#f2ebe5] pb-3 dark:border-zinc-800">
          <div>
            <p className="text-[10px] font-bold uppercase tracking-wider text-gray-400">Investor Detail</p>
            <h2 className="mt-0.5 text-lg font-extrabold text-gray-950 dark:text-white">{profile.name}</h2>
            <p className="text-[11px] text-gray-500">
              Status: {profile.is_active ? 'Active' : 'Inactive'}
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setPrintOpen(true)}
              className="inline-flex h-8 items-center gap-1 rounded-lg bg-[#18181b] px-2.5 text-xs font-bold text-white cursor-pointer"
            >
              <Printer className="h-3.5 w-3.5" />
              Print Ledger
            </button>
            <button
              type="button"
              disabled={!props.canProfileWrite}
              onClick={() => props.onEditInvestor(profile)}
              className="h-8 rounded-lg border border-[#e2d8ce] px-2.5 text-xs font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer"
            >
              Edit
            </button>
            {props.companyAccountant && props.investmentOn && (
              <button
                type="button"
                onClick={() => props.onShareAgreement(profile)}
                className="h-8 rounded-lg border border-[#e2d8ce] px-2.5 text-xs font-bold dark:border-zinc-700 cursor-pointer"
              >
                Share Agreement
              </button>
            )}
            <button
              type="button"
              disabled={!props.canFundWrite}
              onClick={() => props.onReturnPrincipal(profile.id)}
              className="h-8 rounded-lg border border-[#e2d8ce] px-2.5 text-xs font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer"
            >
              Return principal
            </button>
            <button
              type="button"
              aria-label="Close investor details"
              onClick={props.onClose}
              className="flex h-8 w-8 items-center justify-center rounded-full border border-[#e2d8ce] text-gray-600 hover:bg-gray-100 dark:border-zinc-700 dark:text-gray-300 dark:hover:bg-zinc-800 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div role="tablist" aria-label="Investor setup sections" className="mt-3 flex flex-wrap gap-1.5 border-b border-[#f2ebe5] pb-2.5 dark:border-zinc-800">
          {([
            { id: 'overview', label: 'Overview & Ledger' },
            ...(props.companyAccountant ? [{ id: 'share', label: 'Share & Calendar' }] as const : []),
            { id: 'interim', label: 'Monthly Interim' },
            ...(props.companyAccountant ? [{ id: 'portal', label: 'Portal Binding' }] as const : []),
          ] as const).map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`h-7 rounded-full px-3 text-[11px] font-bold transition cursor-pointer ${
                activeTab === tab.id
                  ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                  : 'border border-[#e2d8ce] bg-white text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-300'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="mt-4 space-y-4 text-xs">
          {/* Tab 1: Overview & Ledger */}
          {activeTab === 'overview' && (
            <>
              <section aria-label="Summary KPIs" className="rounded-xl border border-[#e5ddd4] p-3 dark:border-zinc-800">
                <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Fund Summary KPIs</h3>
                {summaryQuery.isPending ? (
                  <p className="mt-1 text-[11px] text-gray-500">Loading summary…</p>
                ) : summary ? (
                  <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3">
                    <div className="rounded-lg bg-[#faf8f6] p-2 dark:bg-zinc-900"><span className="text-[10px] text-gray-500">Credit Total</span><div className="font-extrabold">{money(summary.credit_total)}</div></div>
                    <div className="rounded-lg bg-[#faf8f6] p-2 dark:bg-zinc-900"><span className="text-[10px] text-gray-500">Used</span><div className="font-extrabold">{money(summary.used_total)}</div></div>
                    <div className="rounded-lg bg-[#faf8f6] p-2 dark:bg-zinc-900"><span className="text-[10px] text-gray-500">Available</span><div className="font-extrabold">{money(summary.available_amount)}</div></div>
                    <div className="rounded-lg bg-[#faf8f6] p-2 dark:bg-zinc-900"><span className="text-[10px] text-gray-500">Principal Returned</span><div className="font-extrabold">{money(summary.principal_return_total)}</div></div>
                    <div className="rounded-lg bg-[#faf8f6] p-2 dark:bg-zinc-900"><span className="text-[10px] text-gray-500">Investor Share Total</span><div className="font-extrabold">{money(summary.investor_share_total)}</div></div>
                    <div className="rounded-lg bg-[#faf8f6] p-2 dark:bg-zinc-900"><span className="text-[10px] text-gray-500">Profit Payable</span><div className="font-extrabold">{money(summary.investor_profit_payable)}</div></div>
                  </div>
                ) : (
                  <p className="mt-1 text-[11px] text-gray-500">Summary unavailable.</p>
                )}
              </section>

              {props.companyAccountant && (
                <section aria-label="Profit Periods" className="rounded-xl border border-[#e5ddd4] p-3 dark:border-zinc-800">
                  <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Profit Periods</h3>
                  {periodsQuery.data?.periods.length ? (
                    <ul className="mt-1.5 divide-y divide-gray-100 text-[11px] dark:divide-zinc-800">
                      {periodsQuery.data.periods.map((p) => (
                        <li key={`${p.period_start}-${p.period_end}`} className="flex justify-between gap-2 py-1">
                          <span>{p.period_start} → {p.period_end}</span>
                          <span className="font-semibold">{p.reconciliation_status.replaceAll('_', ' ')}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-[11px] text-gray-500">No profit periods available.</p>
                  )}
                </section>
              )}

              {props.companyAccountant && (
                <section aria-label="Exit History" className="rounded-xl border border-[#e5ddd4] p-3 dark:border-zinc-800">
                  <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Exit History</h3>
                  {exitsQuery.data?.results.length ? (
                    <ul className="mt-1.5 divide-y divide-gray-100 text-[11px] dark:divide-zinc-800">
                      {exitsQuery.data.results.map((ex) => (
                        <li key={ex.id} className="flex justify-between gap-2 py-1">
                          <span>Requested {new Date(ex.requested_at).toLocaleDateString()} · Deadline {new Date(ex.notice_deadline).toLocaleDateString()}</span>
                          <span className="font-bold">{ex.status.replaceAll('_', ' ')}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-[11px] text-gray-500">No Exit requests recorded.</p>
                  )}
                </section>
              )}
            </>
          )}

          {/* Tab 2: Share Agreements & Profit Calendar */}
          {activeTab === 'share' && props.companyAccountant && (
            <>
              <section aria-label="Share Agreements" className="rounded-xl border border-[#e5ddd4] p-3 dark:border-zinc-800">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Share Agreements</h3>
                  {props.investmentOn && (
                    <button
                      type="button"
                      onClick={() => props.onShareAgreement(profile)}
                      className="h-7 rounded-md bg-[#18181b] px-2.5 text-[10px] font-bold text-white dark:bg-white dark:text-black cursor-pointer"
                    >
                      Configure Share %
                    </button>
                  )}
                </div>
                {agreementsQuery.data?.length ? (
                  <ul className="mt-2 space-y-1 text-[11px] text-gray-600 dark:text-gray-300">
                    {agreementsQuery.data.map((ag) => (
                      <li key={ag.id} className="flex justify-between gap-2">
                        <span>{ag.share_percentage}% (from {new Date(ag.effective_at).toLocaleDateString()})</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-1 text-[11px] text-gray-500">No share agreements recorded.</p>
                )}
              </section>

              <ProfitCalendarSettings
                companyId={props.companyId}
                userId={props.userId}
                investorId={props.investor.id}
                investorName={profile.name}
                enabled={props.investmentOn}
              />
            </>
          )}

          {/* Tab 3: Monthly Interim Plan & History */}
          {activeTab === 'interim' && (
            <section aria-label="Monthly Interim Plan and History" className="rounded-xl border border-[#e5ddd4] p-3 dark:border-zinc-800">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Monthly Interim Plan &amp; History</h3>
                {props.onOpenInterim && (
                  <button
                    type="button"
                    onClick={() => {
                      props.onOpenInterim?.(profile.id);
                      props.onClose();
                    }}
                    className="h-7 rounded-md bg-[#18181b] px-2.5 text-[10px] font-bold text-white dark:bg-white dark:text-black cursor-pointer"
                  >
                    Manage / Pay Monthly Interim
                  </button>
                )}
              </div>
              {interimConfigsQuery.data?.results.length ? (
                <ul className="mt-2 space-y-1 text-[11px] text-gray-600 dark:text-gray-300">
                  {interimConfigsQuery.data.results.map((cfg) => (
                    <li key={cfg.id}>
                      {money(cfg.amount)} / month · from {cfg.effective_date}
                      {cfg.cycle_day ? ` · Cycle day ${cfg.cycle_day}` : ''}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1.5 text-[11px] text-gray-500">No Monthly Interim plan configured.</p>
              )}
              {interimQuery.data?.due_items.length ? (
                <div className="mt-2.5 rounded-lg border border-amber-200 bg-amber-50/70 p-2 text-[11px] text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
                  <strong>{interimQuery.data.due_items.length} due item(s)</strong> ({money(interimQuery.data.due_total)}) pending for {profile.name}.
                </div>
              ) : null}
              {interimQuery.data?.payments.length ? (
                <ul className="mt-2 divide-y divide-gray-100 text-[11px] dark:divide-zinc-800">
                  {interimQuery.data.payments.slice(0, 10).map((pay) => (
                    <li key={pay.id ?? pay.payment_id} className="flex items-center justify-between gap-2 py-1">
                      <span>{pay.period_month.slice(0, 7)} · {pay.branch_name} ({pay.account_name}) {pay.is_reversed ? '· REVERSED' : ''}</span>
                      <span className="font-bold">{money(pay.amount)}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </section>
          )}

          {/* Tab 4: Portal Binding */}
          {activeTab === 'portal' && props.companyAccountant && (
            <section aria-label="Portal Binding" className="rounded-xl border border-[#e5ddd4] p-3 dark:border-zinc-800">
              <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Investor Portal Binding</h3>
              {portalQuery.isPending ? (
                <p className="mt-1 text-[11px] text-gray-500">Checking Portal access…</p>
              ) : portalQuery.data ? (
                <div className="mt-2 space-y-2">
                  <p className="text-[11px] text-emerald-700 dark:text-emerald-300">
                    Bound to <strong>{portalQuery.data.login_id}</strong>
                  </p>
                  <form
                    className="flex flex-wrap items-end gap-2"
                    onSubmit={(e) => { e.preventDefault(); if (revokeReason.trim()) revokeMutation.mutate(); }}
                  >
                    <input
                      value={revokeReason}
                      onChange={(e) => setRevokeReason(e.target.value)}
                      placeholder="Revocation reason"
                      required
                      maxLength={300}
                      className="h-8 flex-1 rounded-lg border border-gray-200 px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    />
                    <button
                      type="submit"
                      disabled={!revokeReason.trim() || revokeMutation.isPending}
                      className="h-8 rounded-lg border border-red-300 px-2.5 text-xs font-bold text-red-700 disabled:opacity-50"
                    >
                      {revokeMutation.isPending ? 'Revoking…' : 'Revoke access'}
                    </button>
                  </form>
                </div>
              ) : (
                <form
                  className="mt-2 flex flex-wrap items-end gap-2"
                  onSubmit={(e) => { e.preventDefault(); if (portalLoginId.trim()) bindMutation.mutate(); }}
                >
                  <input
                    value={portalLoginId}
                    onChange={(e) => setPortalLoginId(e.target.value)}
                    placeholder="Verified login ID"
                    required
                    maxLength={150}
                    className="h-8 flex-1 rounded-lg border border-gray-200 px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                  />
                  <button
                    type="submit"
                    disabled={!portalLoginId.trim() || bindMutation.isPending}
                    className="h-8 rounded-lg bg-[#18181b] px-2.5 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black"
                  >
                    {bindMutation.isPending ? 'Linking…' : 'Link Investor login'}
                  </button>
                </form>
              )}
              {(bindMutation.error || revokeMutation.error) && (
                <p role="alert" className="mt-1 text-[11px] text-red-600">
                  {((bindMutation.error || revokeMutation.error) as Error).message}
                </p>
              )}
            </section>
          )}
        </div>
      </div>
      {printOpen && (
        <FormalPrintModal
          spec={(() => {
            const spec: FormalDocumentSpec = {
              companyName: 'VIRMS',
              title: `Investor Fund Ledger — ${profile.name}`,
              subtitle: `Status: ${profile.is_active ? 'Active' : 'Inactive'}`,
              documentCode: `INV-${profile.id.slice(0, 8).toUpperCase()}`,
              orientation: 'portrait',
              metadata: [
                { label: 'Investor', value: profile.name },
                { label: 'Status', value: profile.is_active ? 'Active' : 'Inactive' },
              ],
              kpis: summary
                ? [
                    { label: 'Credit Total', value: money(summary.credit_total) },
                    { label: 'Used Total', value: money(summary.used_total) },
                    { label: 'Available Fund', value: money(summary.available_amount) },
                    { label: 'Principal Returned', value: money(summary.principal_return_total) },
                    { label: 'Profit Payable', value: money(summary.investor_profit_payable) },
                  ]
                : [],
              sections: [
                {
                  title: 'Profit Periods',
                  columns: [
                    { key: 'period', label: 'Period', align: 'left', format: 'text' },
                    { key: 'status', label: 'Reconciliation Status', align: 'left', format: 'text' },
                  ],
                  rows: (periodsQuery.data?.periods ?? []).map((p) => ({
                    period: `${p.period_start} → ${p.period_end}`,
                    status: p.reconciliation_status.replaceAll('_', ' '),
                  })),
                },
              ],
              signatures: ['Prepared By', 'Accountant', 'Investor'],
            };
            return spec;
          })()}
          csvFilename={`investor-ledger-${profile.name.toLowerCase().replace(/\s+/g, '-')}`}
          onClose={() => setPrintOpen(false)}
        />
      )}
    </div>
  );
}
