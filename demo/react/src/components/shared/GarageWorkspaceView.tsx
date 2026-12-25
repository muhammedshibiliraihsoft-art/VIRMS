import React, { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { authApi } from '../../api/authApi';
import { garageApi } from '../../api/garageApi';
import { hasCompanyBranchReadRole, useCompanyModuleStates } from '../../api/queries';
import { queryKeys } from '../../api/queryKeys';
import { useAuth } from '../../auth/AuthContext';
import { GarageNewJob } from './GarageNewJob';
import { GarageCustomerFinance } from './GarageCustomerFinance';
import { GarageStockCosts } from './GarageStockCosts';
import { GarageStatusHistory } from './GarageStatusHistory';
import { PageKpiRow } from './PageKpiRow';
import { EntityViewToggle, EntityViewMode } from './EntityViewToggle';
import { LockedTableShell, LOCKED_TABLE_THEAD_CLASS, LOCKED_TABLE_TBODY_CLASS, ENTITY_CARD_GRID_CLASS } from './LockedTableShell';

/** Garage records are read from the Company API, never from the prototype dataset. */
const GarageJobsWorkspace: React.FC = () => {
  const { status, user, currentCompany } = useAuth();
  const queryClient = useQueryClient();
  const modules = useCompanyModuleStates();
  const companyId = currentCompany?.id ?? '';
  const userId = user?.id ?? '';
  const allowed = status === 'authenticated' && !!companyId && hasCompanyBranchReadRole(user);
  const [page, setPage] = useState(1);
  const [branchFilter, setBranchFilter] = useState('');
  const [contextFilter, setContextFilter] = useState<'ALL' | 'STOCK' | 'EXTERNAL_CUSTOMER'>('ALL');
  const [statusFilter, setStatusFilter] = useState<'ALL' | 'OPEN' | 'COMPLETED'>('ALL');
  const [paymentFilter, setPaymentFilter] = useState<'ALL' | 'unpaid' | 'paid'>('ALL');
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [workPage, setWorkPage] = useState(1);
  const [description, setDescription] = useState('');
  const [creating, setCreating] = useState(false);
  const [creatingBusy, setCreatingBusy] = useState(false);
  const [financeBusy, setFinanceBusy] = useState(false);
  const [viewMode, setViewMode] = useState<EntityViewMode>('rows');
  const garageEnabled = modules.isSuccess && modules.data.modules.some(row => row.code === 'garage' && row.state === 'enabled');
  const accountingEnabled = modules.isSuccess && modules.data.modules.some(row => row.code === 'accounting' && row.state === 'enabled');
  const isAccountant = Boolean(currentCompany?.roles.includes('accountant'));
  const canWrite = isAccountant && garageEnabled;
  const canSettleAccounting = isAccountant && accountingEnabled;

  useEffect(() => {
    const t = window.setTimeout(() => { setDebouncedSearch(searchInput.trim()); setPage(1); }, 250);
    return () => window.clearTimeout(t);
  }, [searchInput]);

  useEffect(() => { setPage(1); setBranchFilter(''); setContextFilter('ALL'); setStatusFilter('ALL'); setPaymentFilter('ALL'); setSearchInput(''); setDebouncedSearch(''); setSelectedId(null); setWorkPage(1); setDescription(''); setCreating(false); setCreatingBusy(false); setFinanceBusy(false); }, [companyId, userId]);
  const branchesQuery = useQuery({
    queryKey: queryKeys.branches(userId, companyId, 0),
    queryFn: async ({ signal }) => {
      const all: Array<{ id: string; name: string }> = [];
      let p = 1;
      while (true) {
        const res = await authApi.branches(companyId, p, signal);
        all.push(...res.results);
        if (!res.next) break;
        p += 1;
      }
      return all;
    },
    enabled: allowed && typeof authApi.branches === 'function',
    retry: false,
  });
  const branches = useMemo(() => branchesQuery.data ?? currentCompany?.branches ?? [], [branchesQuery.data, currentCompany?.branches]);
  const jobs = useQuery({
    queryKey: ['garage', userId, companyId, 'jobs', page, branchFilter, contextFilter, statusFilter, paymentFilter, debouncedSearch],
    queryFn: ({ signal }) => garageApi.jobs(companyId, page, signal, {
      branchId: branchFilter || undefined,
      context: contextFilter === 'ALL' ? undefined : contextFilter,
      status: statusFilter === 'ALL' ? undefined : statusFilter,
      paymentStatus: paymentFilter === 'ALL' ? undefined : paymentFilter,
      search: debouncedSearch || undefined,
    }),
    enabled: allowed,
    retry: false,
  });
  const jobSummary = useQuery({
    queryKey: ['garage', userId, companyId, 'jobs', 'dashboard-summary', branchFilter],
    queryFn: ({ signal }) => garageApi.jobSummary(companyId, branchFilter || undefined, signal),
    enabled: allowed && typeof garageApi.jobSummary === 'function',
    retry: false,
  });
  const job = useQuery({ queryKey: ['garage', userId, companyId, 'job', selectedId], queryFn: ({ signal }) => garageApi.job(companyId, selectedId!, signal), enabled: allowed && !!selectedId, retry: false });
  const work = useQuery({ queryKey: ['garage', userId, companyId, 'work', selectedId, workPage], queryFn: ({ signal }) => garageApi.work(companyId, selectedId!, workPage, signal), enabled: allowed && !!selectedId, retry: false });
  const addWork = useMutation({ mutationFn: (text: string) => garageApi.addWork(companyId, userId, selectedId!, text), onSuccess: async () => { setDescription(''); await queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId, 'work', selectedId] }); } });
  const changeStatus = useMutation({ mutationFn: () => garageApi.setStatus(companyId, userId, selectedId!, job.data!.status === 'OPEN' ? 'COMPLETED' : 'OPEN', job.data!.status_version), onSuccess: async () => { await queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId] }); } });

  return <div className="space-y-2.5 sm:space-y-3">
    <header className="border-b border-[#f2ebe5] pb-2 dark:border-zinc-800"><h1 className="text-lg font-extrabold text-gray-950 dark:text-white sm:text-xl">Garage Jobs</h1><p className="mt-0.5 text-[11px] text-gray-500">Company records</p></header>
    <PageKpiRow
      items={[
        { label: 'Total Jobs', value: String(jobSummary.data?.total_jobs ?? '—') },
        { label: 'Open', value: String(jobSummary.data?.open_jobs ?? '—') },
        { label: 'Completed', value: String(jobSummary.data?.completed_jobs ?? '—') },
        { label: 'External Customer Jobs', value: String(jobSummary.data?.external_customer_jobs ?? '—') },
      ]}
      status={jobSummary.isLoading ? 'loading' : !allowed || jobSummary.isError || !jobSummary.data ? 'unavailable' : 'ready'}
    />
    {modules.isSuccess && !garageEnabled && (
      <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
        Garage module is OFF. New jobs and job edits are blocked; pre-OFF receivables and cost payables remain settleable while Accounting is ON.
      </div>
    )}
    {!allowed ? <p className="text-sm text-gray-500">A permitted Company account is required.</p> : <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {canWrite && !creating && <button type="button" disabled={financeBusy} onClick={() => setCreating(true)} className="rounded-full bg-[var(--theme-primary)] px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-40 cursor-pointer">New job</button>}
          <select aria-label="Filter by Branch" value={branchFilter} onChange={e => { setBranchFilter(e.target.value); setPage(1); }} className="h-8 rounded-full border border-[#e2d8ce] bg-white px-3 text-xs font-semibold dark:border-zinc-700 dark:bg-zinc-900">
            <option value="">All Branches</option>
            {branches.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
          <div className="inline-flex rounded-full border border-[#e2d8ce] bg-white p-0.5 text-[11px] font-bold dark:border-zinc-700 dark:bg-zinc-900" role="group" aria-label="Filter by Context">
            {([['ALL', 'All'], ['STOCK', 'Stock'], ['EXTERNAL_CUSTOMER', 'Customer']] as const).map(([id, label]) => (
              <button key={id} type="button" onClick={() => { setContextFilter(id); setPage(1); }} className={`rounded-full px-2.5 py-1 transition cursor-pointer ${contextFilter === id ? 'bg-[#18181b] text-white dark:bg-white dark:text-black' : 'text-gray-600 dark:text-gray-300'}`}>{label}</button>
            ))}
          </div>
          <select aria-label="Filter by Status" value={statusFilter} onChange={e => { setStatusFilter(e.target.value as 'ALL' | 'OPEN' | 'COMPLETED'); setPage(1); }} className="h-8 rounded-full border border-[#e2d8ce] bg-white px-3 text-xs font-semibold dark:border-zinc-700 dark:bg-zinc-900">
            <option value="ALL">All Status</option>
            <option value="OPEN">Open</option>
            <option value="COMPLETED">Completed</option>
          </select>
          <select aria-label="Filter by Payment" value={paymentFilter} onChange={e => { setPaymentFilter(e.target.value as 'ALL' | 'unpaid' | 'paid'); setPage(1); }} className="h-8 rounded-full border border-[#e2d8ce] bg-white px-3 text-xs font-semibold dark:border-zinc-700 dark:bg-zinc-900">
            <option value="ALL">All Payments</option>
            <option value="unpaid">Unpaid</option>
            <option value="paid">Paid</option>
          </select>
          <input
            type="text"
            maxLength={80}
            aria-label="Search jobs"
            placeholder="Search reg, model, customer..."
            value={searchInput}
            onChange={e => setSearchInput(e.target.value)}
            className="h-8 w-44 rounded-full border border-[#e2d8ce] bg-white px-3 text-xs outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-900 dark:text-white"
          />
        </div>
        <EntityViewToggle value={viewMode} onChange={setViewMode} />
      </div>
      {canWrite && creating && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !creatingBusy) setCreating(false);
          }}
        >
          <div className="w-full max-w-2xl max-h-[90vh] overflow-y-auto rounded-2xl shadow-2xl">
            <GarageNewJob companyId={companyId} userId={userId} onBusyChange={setCreatingBusy} onClose={() => { if (!creatingBusy) setCreating(false); }} onCreated={created => { setCreating(false); setCreatingBusy(false); setPage(1); setWorkPage(1); setDescription(''); addWork.reset(); changeStatus.reset(); setSelectedId(created.id); void queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId, 'jobs'] }); }} />
          </div>
        </div>
      )}
      {jobs.isPending && <p role="status" className="text-sm text-gray-500">Loading jobs…</p>}
      {jobs.isError && <p role="alert" className="text-sm text-red-600">Jobs could not be loaded. Please try again. <button type="button" onClick={() => void jobs.refetch()} className="underline">Retry</button></p>}
      {jobs.isSuccess && <section aria-label="Jobs" className="space-y-2">
        {jobs.data.results.length === 0 && <p className="rounded-xl border border-[#eee6de] bg-white p-4 text-sm text-gray-500 dark:border-zinc-800 dark:bg-zinc-900">No jobs found.</p>}
        {jobs.data.results.length > 0 && (
          viewMode === 'rows' ? (
            <>
            <div className="space-y-2 md:hidden">
              {jobs.data.results.map(row => {
                const isUnpaid = row.context === 'EXTERNAL_CUSTOMER' && row.customer_charge != null && Number(row.outstanding ?? '0') > 0;
                return (
                <button
                  key={row.id}
                  type="button"
                  disabled={financeBusy || addWork.isPending || changeStatus.isPending}
                  onClick={() => {
                    setSelectedId(row.id); setWorkPage(1); setDescription(''); addWork.reset(); changeStatus.reset();
                  }}
                  className={`w-full rounded-xl border p-3 text-left shadow-xs transition active:scale-[0.99] disabled:opacity-60 ${isUnpaid ? 'border-red-300 bg-red-50/70 dark:border-red-900/70 dark:bg-red-950/25' : 'border-[#e5ddd4] bg-white dark:border-zinc-800 dark:bg-zinc-900'}`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="min-w-0 text-sm font-extrabold text-gray-950 dark:text-white break-words">
                      {row.vehicle_registration} · {row.vehicle_model}
                    </span>
                    <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${row.status === 'OPEN' ? 'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300' : 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300'}`}>
                      {row.status === 'OPEN' ? 'Open' : 'Completed'}
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-gray-600 dark:text-gray-300">
                    {row.branch_name} · {row.context === 'STOCK' ? 'Stock vehicle' : `${row.contact_name}${row.contact_phone ? ` · ${row.contact_phone}` : ''}`}
                  </p>
                  <div className="mt-2 flex items-center justify-between gap-2 border-t border-[#f2ebe5] pt-2 text-xs dark:border-zinc-800">
                    <span className="rounded-full border border-[#e2d8ce] bg-[#faf7f4] px-2 py-0.5 text-[9px] font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300">
                      {row.context === 'STOCK' ? 'Stock' : 'Customer'}
                    </span>
                    <span className={`font-bold tabular-nums ${isUnpaid ? 'text-red-700 dark:text-red-300' : 'text-gray-900 dark:text-gray-100'}`}>
                      {row.customer_charge != null ? `₹${row.customer_charge} · Due ₹${row.outstanding}` : '—'}
                    </span>
                  </div>
                </button>
                );
              })}
              <div className="flex items-center justify-between gap-2 pt-1 text-xs text-gray-500">
                <span>Page {page} · {jobs.data.count} jobs</span>
                <span className="flex gap-2">
                  <button type="button" disabled={!jobs.data.previous} onClick={() => setPage(p => p - 1)} className="min-h-10 rounded-md border border-[#e2d8ce] px-3 font-bold disabled:opacity-40 dark:border-zinc-700">Previous</button>
                  <button type="button" disabled={!jobs.data.next} onClick={() => setPage(p => p + 1)} className="min-h-10 rounded-md border border-[#e2d8ce] px-3 font-bold disabled:opacity-40 dark:border-zinc-700">Next</button>
                </span>
              </div>
            </div>
            <div className="hidden md:block">
            <LockedTableShell
              footer={
                <div className="flex items-center justify-between gap-2 text-xs text-gray-500">
                  <span>Page {page} · {jobs.data.count} jobs</span>
                  <span className="flex gap-2">
                    <button type="button" disabled={!jobs.data.previous} onClick={() => setPage(p => p - 1)} className="rounded-md border border-[#e2d8ce] px-2.5 py-1 font-bold disabled:opacity-40 dark:border-zinc-700 cursor-pointer">Previous</button>
                    <button type="button" disabled={!jobs.data.next} onClick={() => setPage(p => p + 1)} className="rounded-md border border-[#e2d8ce] px-2.5 py-1 font-bold disabled:opacity-40 dark:border-zinc-700 cursor-pointer">Next</button>
                  </span>
                </div>
              }
            >
              <table className="w-full border-collapse text-left text-xs">
                <thead className={LOCKED_TABLE_THEAD_CLASS}>
                  <tr>
                    <th className="px-3.5 py-2">Vehicle</th>
                    <th className="px-3.5 py-2">Branch / Contact</th>
                    <th className="px-3.5 py-2">Context</th>
                    <th className="px-3.5 py-2 text-right">Charge / Due</th>
                    <th className="px-3.5 py-2 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                  {jobs.data.results.map(row => {
                    const isUnpaid = row.context === 'EXTERNAL_CUSTOMER' && row.customer_charge != null && Number(row.outstanding ?? '0') > 0;
                    return (
                    <tr
                      key={row.id}
                      onClick={() => {
                        if (financeBusy || addWork.isPending || changeStatus.isPending) return;
                        setSelectedId(row.id); setWorkPage(1); setDescription(''); addWork.reset(); changeStatus.reset();
                      }}
                      className={`cursor-pointer ${isUnpaid ? 'bg-red-50/60 hover:bg-red-100/60 dark:bg-red-950/20 dark:hover:bg-red-950/35' : 'hover:bg-[var(--theme-primary-subtle)]'}`}
                    >
                      <td className="px-3.5 py-2.5">
                        <button
                          type="button"
                          disabled={financeBusy || addWork.isPending || changeStatus.isPending}
                          onClick={(event) => {
                            event.stopPropagation();
                            setSelectedId(row.id); setWorkPage(1); setDescription(''); addWork.reset(); changeStatus.reset();
                          }}
                          className="text-left font-extrabold text-gray-950 dark:text-white cursor-pointer"
                        >
                          {row.vehicle_registration} · {row.vehicle_model}
                        </button>
                      </td>
                      <td className="px-3.5 py-2.5 text-[11px] text-gray-600 dark:text-gray-300">
                        {row.branch_name} · {row.context === 'STOCK' ? 'Stock vehicle' : `${row.contact_name}${row.contact_phone ? ` · ${row.contact_phone}` : ''}`}
                      </td>
                      <td className="whitespace-nowrap px-3.5 py-2.5">
                        <span className="rounded-full border border-[#e2d8ce] bg-[#faf7f4] px-2 py-0.5 text-[9px] font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300">
                          {row.context === 'STOCK' ? 'Stock' : 'Customer'}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-right font-bold tabular-nums text-gray-800 dark:text-gray-200">
                        {row.customer_charge != null ? `₹${row.customer_charge} · Due ₹${row.outstanding}` : '—'}
                      </td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-right">
                        <span className={`inline-block rounded-full px-2.5 py-0.5 text-[10px] font-bold ${row.status === 'OPEN' ? 'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300' : 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300'}`}>
                          {row.status === 'OPEN' ? 'Open' : 'Completed'}
                        </span>
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </LockedTableShell>
            </div>
            </>
          ) : (
            <div className={ENTITY_CARD_GRID_CLASS}>
              {jobs.data.results.map(row => {
                const isUnpaid = row.context === 'EXTERNAL_CUSTOMER' && row.customer_charge != null && Number(row.outstanding ?? '0') > 0;
                return (
                <button
                  type="button"
                  key={row.id}
                  disabled={financeBusy || addWork.isPending || changeStatus.isPending}
                  onClick={() => { setSelectedId(row.id); setWorkPage(1); setDescription(''); addWork.reset(); changeStatus.reset(); }}
                  className={`flex flex-col justify-between rounded-lg border p-3 text-left transition cursor-pointer ${isUnpaid ? 'border-red-300 bg-red-50/75 hover:border-red-400 dark:border-red-900/70 dark:bg-red-950/25 dark:hover:border-red-800' : 'border-[#e5ddd4] bg-white hover:border-[#dfd4c8] dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-zinc-700'}`}
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <span className="truncate text-xs font-extrabold text-gray-950 dark:text-white">{row.vehicle_registration}</span>
                      <span className={`shrink-0 rounded-full px-2 py-0.5 text-[9px] font-bold ${row.status === 'OPEN' ? 'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300' : 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300'}`}>
                        {row.status === 'OPEN' ? 'Open' : 'Completed'}
                      </span>
                    </div>
                    <div className="mt-0.5 truncate text-[11px] font-semibold text-gray-700 dark:text-gray-300">{row.vehicle_model}</div>
                    <div className="mt-0.5 truncate text-[10px] text-gray-500">{row.branch_name} · {row.context === 'STOCK' ? 'Stock' : row.contact_name}</div>
                  </div>
                  {row.customer_charge != null && (
                    <div className={`mt-2 border-t pt-2 text-[11px] font-bold tabular-nums ${isUnpaid ? 'border-red-200 text-red-700 dark:border-red-900/60 dark:text-red-300' : 'border-[#f0eae4] text-gray-900 dark:border-zinc-800 dark:text-gray-100'}`}>
                      Charge ₹{row.customer_charge} · Due ₹{row.outstanding}
                    </div>
                  )}
                </button>
                );
              })}
            </div>
          )
        )}
        {viewMode === 'cards' && <div className="flex items-center justify-between gap-2 pt-1 text-xs text-gray-500"><span>Page {page} · {jobs.data.count} jobs</span><span className="flex gap-3"><button type="button" disabled={!jobs.data.previous} onClick={() => setPage(p => p - 1)} className="disabled:opacity-40 cursor-pointer">Previous</button><button type="button" disabled={!jobs.data.next} onClick={() => setPage(p => p + 1)} className="disabled:opacity-40 cursor-pointer">Next</button></span></div>}
      </section>}
      {selectedId && (
        <div
          className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !financeBusy && !addWork.isPending && !changeStatus.isPending) {
              setSelectedId(null);
            }
          }}
        >
          <section aria-label="Job details" className="w-full max-w-3xl max-h-[90vh] overflow-y-auto space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900">
        <div className="flex justify-between gap-2"><h2 className="text-sm font-bold">Job details</h2><button type="button" disabled={financeBusy || addWork.isPending || changeStatus.isPending} onClick={() => setSelectedId(null)} className="text-xs">Close</button></div>
        {job.isPending && <p role="status" className="text-xs">Loading details…</p>}
        {job.isError && <p role="alert" className="text-xs text-red-600">Job details could not be loaded.</p>}
        {job.data && <><p className="text-sm font-semibold">{job.data.vehicle_registration} · {job.data.vehicle_model}</p><p className="text-xs text-gray-500">{job.data.branch_name} · {job.data.status === 'OPEN' ? 'Open' : 'Completed'}</p>{job.data.context === 'EXTERNAL_CUSTOMER' && <p className="text-xs">Customer: {job.data.contact_name}{job.data.contact_phone ? ` · ${job.data.contact_phone}` : ''}</p>}{job.data.customer_charge != null && <p className="text-xs">Charge ₹{job.data.customer_charge} · Received ₹{job.data.received} · Outstanding ₹{job.data.outstanding}</p>}</>}
        {job.data && <GarageStatusHistory key={`status-history-${job.data.id}`} companyId={companyId} userId={userId} jobId={job.data.id} />}
        <h3 className="text-xs font-bold">Work history</h3>
        {work.isPending && <p role="status" className="text-xs">Loading work…</p>}{work.isError && <p role="alert" className="text-xs text-red-600">Work history could not be loaded.</p>}
        {work.isSuccess && <><ul className="space-y-2 text-xs">{work.data.results.map(entry => <li key={entry.id} className="flex flex-wrap justify-between gap-2"><span>{entry.description}</span><span className="text-[11px] text-gray-400">{new Date(entry.created_at).toLocaleString()}</span></li>)}</ul>{work.data.results.length === 0 && <p className="text-xs text-gray-500">No work entries.</p>}<div className="flex gap-3 text-xs"><button type="button" disabled={!work.data.previous} onClick={() => setWorkPage(p => p - 1)} className="disabled:opacity-40">Previous</button><span>Page {workPage}</span><button type="button" disabled={!work.data.next} onClick={() => setWorkPage(p => p + 1)} className="disabled:opacity-40">Next</button></div></>}
        {canWrite && job.data && <><button type="button" disabled={financeBusy || changeStatus.isPending || addWork.isPending} onClick={() => changeStatus.mutate()} className="rounded border border-gray-300 px-3 py-2 text-xs disabled:opacity-40">{job.data.status === 'OPEN' ? 'Complete job' : 'Reopen job'}</button>{changeStatus.isError && <p role="alert" className="text-xs text-red-600">{changeStatus.error instanceof Error ? changeStatus.error.message : 'Status could not be changed.'}</p>}
          {job.data.status === 'OPEN' && <form onSubmit={event => { event.preventDefault(); if (description.trim() && !financeBusy && !changeStatus.isPending) addWork.mutate(description.trim()); }} className="flex flex-wrap gap-2"><label className="sr-only" htmlFor="garage-work">Work description</label><input id="garage-work" value={description} onChange={event => setDescription(event.target.value)} maxLength={500} required placeholder="Work description" className="min-w-0 flex-1 rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900" /><button type="submit" disabled={financeBusy || addWork.isPending || changeStatus.isPending || !description.trim()} className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">Add work</button></form>}{addWork.isError && <p role="alert" className="text-xs text-red-600">{addWork.error instanceof Error ? addWork.error.message : 'Work could not be added.'}</p>}</>}
        {job.data?.context === 'EXTERNAL_CUSTOMER' && <GarageCustomerFinance key={`customer-finance-${job.data.id}`} companyId={companyId} userId={userId} job={job.data} canWrite={!!canWrite} canSettleAccounting={canSettleAccounting} disabled={financeBusy || addWork.isPending || changeStatus.isPending} onBusyChange={setFinanceBusy} accountingEnabled={accountingEnabled} />}
        {job.data?.context === 'STOCK' && <GarageStockCosts key={`stock-costs-${job.data.id}`} companyId={companyId} userId={userId} job={job.data} onBusyChange={setFinanceBusy} canWrite={!!canWrite && !addWork.isPending && !changeStatus.isPending && modules.isSuccess && modules.data.modules.some(row => row.code === 'vehicle_management' && row.state === 'enabled')} canChooseInvestor={!!currentCompany?.company_wide_roles.includes('accountant') && modules.isSuccess && modules.data.modules.some(row => row.code === 'investment' && row.state === 'enabled')} />}
          </section>
        </div>
      )}
    </>}
  </div>;
};

export const GarageWorkspaceView: React.FC = () => <GarageJobsWorkspace />;
