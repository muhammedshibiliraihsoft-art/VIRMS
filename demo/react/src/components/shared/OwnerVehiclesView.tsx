import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Building2,
  CarFront,
  ChevronRight,
  Phone,
  ShieldCheck,
  TrendingUp,
  UserCheck,
  Users,
  Wallet,
  Wrench,
  X,
} from 'lucide-react';
import {
  phase5Api,
  VehicleOperationalSummary,
  VehicleRegisterRow,
} from '../../api/phase5Api';
import { KpiTile, money, moneyPaise } from './ownerPortalPrimitives';
import { VehicleImageSlot } from './VehicleImageSlot';
import { istDateString } from '../../utils/istDate';

export type OwnerVehiclePageKey = 'stock' | 'customer';
type InvestorVehicleStatusFilter = 'all' | 'unsold' | 'sold' | 'advanced';
type CustomerVehicleStatusFilter = 'all' | 'in_work';

const STATUS_BADGE_MAP: Record<string, string> = {
  IN_WORK: 'bg-blue-500/12 text-blue-700 dark:bg-blue-500/20 dark:text-blue-300',
  PURCHASED: 'bg-indigo-500/12 text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-300',
  ADVANCED: 'bg-amber-500/12 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300',
  SOLD: 'bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300',
  IN_SERVICE: 'bg-amber-500/12 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300',
  COMPLETED: 'bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300',
};

const CustomerVehicleReadOnlyModal: React.FC<{
  vehicle: VehicleRegisterRow;
  onClose: () => void;
}> = ({ vehicle, onClose }) => {
  const statusLabel = (vehicle.customer_status ?? vehicle.status).replaceAll('_', ' ');
  return (
    <div
      className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/50 p-0 sm:p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label={`Customer Vehicle · ${vehicle.registration}`}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex w-full max-w-md flex-col gap-3 rounded-t-3xl sm:rounded-3xl border border-black/10 bg-slate-50 p-4 sm:p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950">
        <div className="flex items-start justify-between gap-3 border-b border-black/5 pb-3 dark:border-zinc-800">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              <span className="text-[10px] font-bold uppercase tracking-widest text-indigo-600 dark:text-indigo-400">
                Customer Vehicle
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[9px] font-bold uppercase text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
                <ShieldCheck className="h-3 w-3" /> Read-Only
              </span>
            </div>
            <h2 className="mt-0.5 truncate text-lg font-extrabold text-gray-950 dark:text-white">
              {vehicle.registration} · {vehicle.model}
            </h2>
            <p className="text-[11px] text-gray-500 dark:text-gray-400">
              {vehicle.branch_name} · {statusLabel}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close customer vehicle detail"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-black/5 text-gray-700 hover:bg-black/10 dark:bg-white/10 dark:text-gray-200 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <section className="virms-glass-card rounded-2xl p-3 space-y-1.5 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-gray-500 dark:text-gray-400">Customer Name</span>
            <strong className="font-bold text-gray-950 dark:text-white">
              {vehicle.customer_contact || vehicle.person || '—'}
            </strong>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1 text-gray-500 dark:text-gray-400">
              <Phone className="h-3 w-3" /> Phone
            </span>
            <strong className="font-bold tabular-nums text-gray-950 dark:text-white">
              {vehicle.customer_phone || '—'}
            </strong>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-gray-500 dark:text-gray-400">Garage Jobs</span>
            <strong className="font-bold tabular-nums text-gray-950 dark:text-white">
              {vehicle.customer_job_count}
            </strong>
          </div>
        </section>

        <section className="grid grid-cols-2 gap-2 text-xs">
          <div className="virms-glass-card rounded-xl p-3">
            <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Internal Cost</p>
            <p className="mt-0.5 text-sm font-extrabold tabular-nums text-gray-950 dark:text-white">
              {money(vehicle.customer_cost_total)}
            </p>
          </div>
          <div className="virms-glass-card rounded-xl p-3">
            <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Billed Charge</p>
            <p className="mt-0.5 text-sm font-extrabold tabular-nums text-blue-700 dark:text-blue-300">
              {money(vehicle.customer_charge_total)}
            </p>
          </div>
          <div className="virms-glass-card rounded-xl p-3">
            <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Received</p>
            <p className="mt-0.5 text-sm font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300">
              {money(vehicle.customer_received_total)}
            </p>
          </div>
          <div className="virms-glass-card rounded-xl p-3">
            <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Outstanding</p>
            <p className="mt-0.5 text-sm font-extrabold tabular-nums text-amber-700 dark:text-amber-300">
              {money(vehicle.customer_outstanding_total)}
            </p>
          </div>
        </section>
      </div>
    </div>
  );
};

export const OwnerVehiclesView: React.FC<{
  companyId: string;
  branchId?: string;
  vehicleOpSummary?: VehicleOperationalSummary;
  onSelectStockVehicle: (vehicle: {
    id: string;
    title: string;
    expectedSellingPrice?: string | null;
    isSold?: boolean;
  }) => void;
}> = ({ companyId, branchId, vehicleOpSummary, onSelectStockVehicle }) => {
  const [vehiclePage, setVehiclePage] = useState<OwnerVehiclePageKey>('stock');
  const [statusFilter, setStatusFilter] = useState<
    InvestorVehicleStatusFilter | CustomerVehicleStatusFilter
  >('all');
  const [search, setSearch] = useState('');
  const [hasWorkersOnly, setHasWorkersOnly] = useState(false);
  const [workerDate, setWorkerDate] = useState(() => istDateString());
  const [selectedCustomerVehicle, setSelectedCustomerVehicle] =
    useState<VehicleRegisterRow | null>(null);

  const registerQuery = useQuery({
    queryKey: [
      'owner-portal',
      'vehicle-register',
      companyId,
      branchId ?? 'all',
      vehiclePage,
      statusFilter,
      search,
      hasWorkersOnly,
      hasWorkersOnly ? (workerDate || 'any-day') : '',
    ],
    queryFn: ({ signal }) =>
      phase5Api.vehicleRegister(
        companyId,
        {
          page: 1,
          branchId,
          context: vehiclePage,
          status: statusFilter,
          search: search.trim() || undefined,
          hasWorkers: hasWorkersOnly ? true : undefined,
          workDate: hasWorkersOnly && workerDate ? workerDate : undefined,
        },
        signal,
      ),
    enabled: Boolean(companyId),
  });

  const handleCategoryChange = (nextCategory: OwnerVehiclePageKey) => {
    setVehiclePage(nextCategory);
    setStatusFilter('all');
    setSearch('');
    setHasWorkersOnly(false);
    setSelectedCustomerVehicle(null);
  };

  const rows = registerQuery.data?.results ?? [];
  const summary = registerQuery.data?.summary;

  return (
    <div className="flex flex-col gap-2.5 sm:gap-3">
      {/* Primary Category Switcher Dropdown (Strictly Separated, No Mixed All) */}
      <div className="virms-glass-card rounded-2xl p-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-blue-500/12 text-blue-600 dark:bg-blue-500/20 dark:text-blue-300">
            {vehiclePage === 'stock' ? (
              <CarFront className="h-4 w-4" />
            ) : (
              <Wrench className="h-4 w-4" />
            )}
          </span>
          <div className="min-w-0">
            <p className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
              Vehicle Category
            </p>
            <p className="truncate text-xs font-bold text-gray-900 dark:text-white">
              {vehiclePage === 'stock'
                ? 'Investor Pool Stock & Sales'
                : 'Customer Garage Service Vehicles'}
            </p>
          </div>
        </div>

        <select
          aria-label="Vehicle category"
          value={vehiclePage}
          onChange={(e) => handleCategoryChange(e.target.value as OwnerVehiclePageKey)}
          className="h-9 rounded-full border border-black/10 bg-white px-3.5 text-xs font-extrabold text-gray-950 shadow-sm focus:outline-none focus:ring-2 focus:ring-blue-500/40 dark:border-white/15 dark:bg-zinc-900 dark:text-white cursor-pointer"
        >
          <option value="stock">Investor Vehicles</option>
          <option value="customer">Customer Vehicles</option>
        </select>
      </div>

      {/* SEPARATE PAGE A: INVESTOR VEHICLES */}
      {vehiclePage === 'stock' && (
        <section aria-label="Investor Vehicles Page" className="flex flex-col gap-2.5 sm:gap-3">
          <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
            <KpiTile
              label="Investor Vehicles"
              value={String(summary?.stock_count ?? vehicleOpSummary?.vehicle_count ?? 0)}
              tone="zinc"
              icon={<CarFront className="h-3.5 w-3.5" />}
            />
            <KpiTile
              label="In Stock"
              value={String(
                vehicleOpSummary?.unsold_vehicle_count ??
                  (summary ? summary.stock_purchased + summary.stock_in_work : 0),
              )}
              tone="blue"
              icon={<Building2 className="h-3.5 w-3.5" />}
            />
            <KpiTile
              label="Sold"
              value={String(vehicleOpSummary?.sold_vehicle_count ?? summary?.stock_sold ?? 0)}
              subtext={`Sales: ${money(vehicleOpSummary?.current_sale_price_total)}`}
              tone="emerald"
              icon={<TrendingUp className="h-3.5 w-3.5" />}
            />
            <KpiTile
              label="Buyer Receivable"
              value={money(vehicleOpSummary?.buyer_receivable)}
              subtext={`Net receipts: ${money(vehicleOpSummary?.buyer_net_receipts)}`}
              tone="amber"
              icon={<Wallet className="h-3.5 w-3.5" />}
            />
          </div>

          <div className="virms-glass-card rounded-2xl p-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { key: 'all', label: 'All' },
                  { key: 'unsold', label: 'In Stock' },
                  { key: 'sold', label: 'Sold' },
                  { key: 'advanced', label: 'Advanced' },
                ] as const
              ).map((option) => (
                <button
                  key={option.key}
                  type="button"
                  onClick={() => setStatusFilter(option.key)}
                  className={`rounded-full px-3 py-1 text-xs font-bold whitespace-nowrap cursor-pointer transition ${
                    statusFilter === option.key
                      ? 'bg-blue-600 text-white'
                      : 'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200'
                  }`}
                >
                  {option.label}
                </button>
              ))}
              <div className="inline-flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  aria-pressed={hasWorkersOnly}
                  onClick={() =>
                    setHasWorkersOnly((prev) => {
                      const next = !prev;
                      if (next && !workerDate) setWorkerDate(istDateString());
                      return next;
                    })
                  }
                  className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-bold whitespace-nowrap cursor-pointer transition ${
                    hasWorkersOnly
                      ? 'bg-blue-600 text-white'
                      : 'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200'
                  }`}
                >
                  <Users className="h-3 w-3" />
                  <span>Workers Added</span>
                </button>
                {hasWorkersOnly && (
                  <>
                    <input
                      type="date"
                      aria-label="Worker date"
                      value={workerDate}
                      max={istDateString()}
                      onChange={(e) => setWorkerDate(e.target.value)}
                      className="rounded-full border border-black/10 bg-white/80 px-2.5 py-0.5 text-[11px] font-semibold text-gray-900 dark:border-white/10 dark:bg-zinc-900/70 dark:text-white"
                    />
                    {workerDate && (
                      <button
                        type="button"
                        onClick={() => setWorkerDate('')}
                        className="rounded-full bg-black/5 px-2.5 py-1 text-[10px] font-bold text-gray-700 hover:bg-black/10 dark:bg-white/10 dark:text-gray-200 cursor-pointer whitespace-nowrap"
                      >
                        All days
                      </button>
                    )}
                  </>
                )}
              </div>
            </div>
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search reg, model, investor..."
              aria-label="Search investor vehicles"
              className="w-full sm:w-60 rounded-full border border-black/10 bg-white/70 px-3 py-1.5 text-xs text-gray-900 placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500/40 dark:border-white/10 dark:bg-zinc-900/70 dark:text-white"
            />
          </div>

          {registerQuery.isLoading ? (
            <div className="virms-glass-card rounded-2xl p-4 text-xs text-gray-500">
              Loading investor vehicles…
            </div>
          ) : rows.length === 0 ? (
            <div className="virms-glass-card rounded-2xl p-4 text-xs text-gray-500">
              No investor vehicles match this filter.
            </div>
          ) : (
            <ul
              data-testid="investor-vehicles-grid"
              className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3"
            >
              {rows.map((v) => {
                const badgeClass =
                  STATUS_BADGE_MAP[v.status] ??
                  'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200';
                return (
                  <li
                    key={v.id}
                    className="group virms-glass-card h-full rounded-2xl p-3 flex flex-col justify-between gap-2.5"
                  >
                    <button
                      type="button"
                      onClick={() =>
                        onSelectStockVehicle({
                          id: v.id,
                          title: `${v.registration} · ${v.model}`,
                          expectedSellingPrice: v.expected_selling_price ?? null,
                          isSold: v.is_sold,
                        })
                      }
                      className="flex h-full min-h-[168px] w-full flex-col justify-between gap-2.5 text-left cursor-pointer"
                    >
                      <div className="flex items-start gap-3 min-w-0">
                        <VehicleImageSlot
                          imageUrl={v.image_url}
                          alt={`${v.registration} ${v.model}`}
                          size="thumbnail"
                          enableLightbox
                          lightboxCaption={
                            !v.is_sold && v.expected_selling_price ? (
                              <>
                                Asking Price:{' '}
                                <span className="font-extrabold tabular-nums text-white">
                                  {money(v.expected_selling_price)}
                                </span>
                              </>
                            ) : undefined
                          }
                          className="w-28 sm:w-32"
                        />
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex items-center justify-between gap-1.5">
                            <span className="truncate text-sm font-extrabold text-gray-950 dark:text-white">
                              {v.registration}
                            </span>
                            <span
                              className={`shrink-0 rounded-full px-2 py-0.5 text-[9px] font-bold uppercase ${badgeClass}`}
                            >
                              {v.status.replaceAll('_', ' ')}
                            </span>
                          </div>
                          <p className="truncate text-xs font-semibold text-gray-700 dark:text-gray-200">
                            {v.model}
                          </p>
                          <p className="truncate text-[11px] text-gray-500 dark:text-gray-400">
                            Investor: <strong className="text-gray-800 dark:text-gray-200">{v.person || '—'}</strong>
                          </p>
                          <p className="truncate text-[10px] text-gray-400 dark:text-gray-500">
                            {v.branch_name}
                          </p>
                        </div>
                      </div>

                      <div className="grid grid-cols-3 gap-2 rounded-xl bg-black/[0.03] px-2.5 py-2 text-[11px] dark:bg-white/[0.04]">
                        <div className="min-w-0">
                          <p className="text-[10px] text-gray-500 dark:text-gray-400">Purchase Cost</p>
                          <p className="truncate font-bold tabular-nums text-gray-950 dark:text-white">
                            {money(v.purchase_cost)}
                          </p>
                        </div>
                        <div className="min-w-0">
                          <p className="text-[10px] text-gray-500 dark:text-gray-400">Total Cost</p>
                          <p className="truncate font-bold tabular-nums text-gray-950 dark:text-white">
                            {money(v.total_cost)}
                          </p>
                        </div>
                        <div className="min-w-0">
                          <p className="text-[10px] text-gray-500 dark:text-gray-400">
                            {v.sale_price ? 'Sale Price' : 'Status'}
                          </p>
                          <p className="truncate font-bold tabular-nums text-emerald-700 dark:text-emerald-300">
                            {v.sale_price ? money(v.sale_price) : 'In Stock'}
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center justify-between text-[11px] font-bold text-blue-600 dark:text-blue-400">
                        <span>Full Financial Position</span>
                        <ChevronRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      )}

      {/* SEPARATE PAGE B: CUSTOMER VEHICLES */}
      {vehiclePage === 'customer' && (
        <section aria-label="Customer Vehicles Page" className="flex flex-col gap-2.5 sm:gap-3">
          <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
            <KpiTile
              label="Customer Vehicles"
              value={String(summary?.customer_count ?? rows.length)}
              tone="indigo"
              icon={<UserCheck className="h-3.5 w-3.5" />}
            />
            <KpiTile
              label="In Service"
              value={String(summary?.open_customer_jobs ?? 0)}
              tone="amber"
              icon={<Wrench className="h-3.5 w-3.5" />}
            />
            <KpiTile
              label="Completed"
              value={String(summary?.completed_customer_jobs ?? 0)}
              tone="emerald"
              icon={<ShieldCheck className="h-3.5 w-3.5" />}
            />
            <KpiTile
              label="Total Jobs"
              value={String(summary?.customer_jobs ?? 0)}
              tone="blue"
              icon={<CarFront className="h-3.5 w-3.5" />}
            />
          </div>

          <div className="virms-glass-card rounded-2xl p-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { key: 'all', label: 'All' },
                  { key: 'in_work', label: 'In Service' },
                ] as const
              ).map((option) => (
                <button
                  key={option.key}
                  type="button"
                  onClick={() => setStatusFilter(option.key)}
                  className={`rounded-full px-3 py-1 text-xs font-bold whitespace-nowrap cursor-pointer transition ${
                    statusFilter === option.key
                      ? 'bg-indigo-600 text-white'
                      : 'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200'
                  }`}
                >
                  {option.label}
                </button>
              ))}
              <div className="inline-flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  aria-pressed={hasWorkersOnly}
                  onClick={() =>
                    setHasWorkersOnly((prev) => {
                      const next = !prev;
                      if (next && !workerDate) setWorkerDate(istDateString());
                      return next;
                    })
                  }
                  className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-bold whitespace-nowrap cursor-pointer transition ${
                    hasWorkersOnly
                      ? 'bg-indigo-600 text-white'
                      : 'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200'
                  }`}
                >
                  <Users className="h-3 w-3" />
                  <span>Workers Added</span>
                </button>
                {hasWorkersOnly && (
                  <>
                    <input
                      type="date"
                      aria-label="Worker date"
                      value={workerDate}
                      max={istDateString()}
                      onChange={(e) => setWorkerDate(e.target.value)}
                      className="rounded-full border border-black/10 bg-white/80 px-2.5 py-0.5 text-[11px] font-semibold text-gray-900 dark:border-white/10 dark:bg-zinc-900/70 dark:text-white"
                    />
                    {workerDate && (
                      <button
                        type="button"
                        onClick={() => setWorkerDate('')}
                        className="rounded-full bg-black/5 px-2.5 py-1 text-[10px] font-bold text-gray-700 hover:bg-black/10 dark:bg-white/10 dark:text-gray-200 cursor-pointer whitespace-nowrap"
                      >
                        All days
                      </button>
                    )}
                  </>
                )}
              </div>
            </div>
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search reg, model, customer..."
              aria-label="Search customer vehicles"
              className="w-full sm:w-60 rounded-full border border-black/10 bg-white/70 px-3 py-1.5 text-xs text-gray-900 placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/40 dark:border-white/10 dark:bg-zinc-900/70 dark:text-white"
            />
          </div>

          {registerQuery.isLoading ? (
            <div className="virms-glass-card rounded-2xl p-4 text-xs text-gray-500">
              Loading customer vehicles…
            </div>
          ) : rows.length === 0 ? (
            <div className="virms-glass-card rounded-2xl p-4 text-xs text-gray-500">
              No customer vehicles match this filter.
            </div>
          ) : (
            <ul
              data-testid="customer-vehicles-grid"
              className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4"
            >
              {rows.map((v) => {
                const effectiveStatus = v.customer_status ?? v.status;
                const badgeClass =
                  STATUS_BADGE_MAP[effectiveStatus] ??
                  'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200';
                const hasDue = moneyPaise(v.customer_outstanding_total) > 0n;
                return (
                  <li key={v.id} className="min-w-0">
                    <button
                      type="button"
                      onClick={() => setSelectedCustomerVehicle(v)}
                      className="virms-glass-card flex h-full min-h-[116px] w-full flex-col justify-between gap-2 rounded-2xl p-2.5 text-left cursor-pointer hover:ring-1 hover:ring-indigo-500/30 transition"
                    >
                      <div className="space-y-1 min-w-0">
                        <div className="flex items-start justify-between gap-1">
                          <span className="truncate text-xs font-extrabold text-gray-950 dark:text-white">
                            {v.registration}
                          </span>
                          <span
                            className={`shrink-0 rounded-full px-1.5 py-0.5 text-[8px] font-bold uppercase ${badgeClass}`}
                          >
                            {effectiveStatus.replaceAll('_', ' ')}
                          </span>
                        </div>
                        <p className="truncate text-[11px] font-semibold text-gray-700 dark:text-gray-300">
                          {v.model}
                        </p>
                        <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                          {v.customer_contact || v.person || '—'}
                        </p>
                      </div>

                      <div className="border-t border-black/5 pt-1.5 dark:border-white/10 flex items-center justify-between gap-1">
                        <strong className="truncate text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                          {money(v.customer_charge_total)}
                        </strong>
                        <span
                          className={`shrink-0 text-[10px] font-bold ${
                            hasDue
                              ? 'text-amber-700 dark:text-amber-300'
                              : 'text-gray-500 dark:text-gray-400'
                          }`}
                        >
                          {v.customer_job_count} {v.customer_job_count === 1 ? 'job' : 'jobs'}
                        </span>
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      )}

      {selectedCustomerVehicle && (
        <CustomerVehicleReadOnlyModal
          vehicle={selectedCustomerVehicle}
          onClose={() => setSelectedCustomerVehicle(null)}
        />
      )}
    </div>
  );
};
