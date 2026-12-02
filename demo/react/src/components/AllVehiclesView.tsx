import React, { useState, useMemo, useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Car,
  Search,
  Plus,
  ExternalLink,
  Layers,
  MapPin,
  User,
  Wrench,
  DollarSign,
  X,
} from 'lucide-react';
import { VehicleStatus } from '../types';
import { useCanPresentBusinessWriteActions } from '../auth/RolePresentationContext';
import { useAuth } from '../auth/AuthContext';
import { queryKeys } from '../api/queryKeys';
import { phase5Api, SalePaymentStatus, VehicleRegisterRow } from '../api/phase5Api';
import { authApi } from '../api/authApi';
import { garageApi } from '../api/garageApi';
import { hasCompanyBranchReadRole, useCompanyModuleStates } from '../api/queries';
import { PageKpiItem, PageKpiRow } from './shared/PageKpiRow';
import { EntityViewToggle, EntityViewMode } from './shared/EntityViewToggle';
import { LockedTableShell, LOCKED_TABLE_THEAD_CLASS, LOCKED_TABLE_TBODY_CLASS, ENTITY_CARD_GRID_CLASS } from './shared/LockedTableShell';
import { VehicleImageSlot } from './shared/VehicleImageSlot';
import { useLanguage } from '../i18n/LanguageContext';
import { VehicleImageUploadField } from './shared/VehicleImageUploadField';

export type VehiclePageMode = 'all' | 'stock-investor' | 'customer';

export interface AllVehiclesViewProps {
  mode?: VehiclePageMode;
  onRegisterVehicle: () => void;
  onViewVehicleDetail?: (vehicle: VehicleRegisterRow) => void;
  onSelectRoute?: (routeKey: string) => void;
}

interface VehicleRegisterCard {
  id: string;
  number: string;
  model: string;
  type: string;
  branchName: string;
  person: string;
  personLabel: string;
  status: VehicleStatus | 'Registered';
  totalCost: string | null;
  financialAvailable: boolean;
  source: VehicleRegisterRow;
}

function mapRegisterRow(row: VehicleRegisterRow): VehicleRegisterCard {
  const statuses: Record<VehicleRegisterRow['status'], VehicleStatus | 'Registered'> = {
    IN_WORK: 'In work', SOLD: 'Sold', IN_SERVICE: 'In service', COMPLETED: 'Completed',
    PURCHASED: 'Purchased', REGISTERED: 'Registered',
  };
  return {
    id: row.id,
    number: row.registration,
    model: row.model,
    type: row.type,
    branchName: row.branch_name,
    person: row.person,
    personLabel: row.person_label,
    status: statuses[row.status],
    totalCost: row.total_cost,
    financialAvailable: row.financial_available,
    source: row,
  };
}

function salePaymentBadge(status?: SalePaymentStatus | null) {
  if (!status) return null;
  const styles: Record<SalePaymentStatus, { label: string; cls: string }> = {
    PAID: { label: 'Fully Paid', cls: 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300' },
    PARTIAL: { label: 'Partially Paid', cls: 'border border-orange-200 bg-orange-50 text-orange-700 dark:border-orange-900 dark:bg-orange-950/40 dark:text-orange-300' },
    UNPAID: { label: 'Unpaid', cls: 'border border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300' },
  };
  const cfg = styles[status];
  return <span className={`rounded-full px-2 py-0.5 text-[9px] font-bold ${cfg.cls}`}>{cfg.label}</span>;
}

function formatApiMoney(value: string | null): string {
  if (value === null) return 'Unavailable';
  const match = /^(-?)(\d+)\.(\d{2})$/.exec(value);
  if (!match) return 'Unavailable';
  const grouped = new Intl.NumberFormat('en-IN').format(BigInt(match[2]));
  return `₹${match[1]}${grouped}.${match[3]}`;
}

export const AllVehiclesView: React.FC<AllVehiclesViewProps> = ({
  mode = 'all',
  onRegisterVehicle,
  onViewVehicleDetail,
  onSelectRoute,
}) => {
  const canPresentWriteActions = useCanPresentBusinessWriteActions();
  const { status: authStatus, user, currentCompany } = useAuth();
  const { t } = useLanguage();
  const moduleQuery = useCompanyModuleStates();
  const [searchQuery, setSearchQuery] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [page, setPage] = useState(1);
  // Internal filter state defaults based on mode
  const [typeFilter, setTypeFilter] = useState<'All' | 'Stock / Investor' | 'Customer'>(() => {
    if (mode === 'stock-investor') return 'Stock / Investor';
    if (mode === 'customer') return 'Customer';
    return 'All';
  });
  const [statusFilter, setStatusFilter] = useState<string>('All');
  const [investorFilterId, setInvestorFilterId] = useState<string>('');
  const [viewMode, setViewMode] = useState<EntityViewMode>('cards');

  // Sync type filter when incoming mode changes
  useEffect(() => {
    if (mode === 'stock-investor') {
      setTypeFilter('Stock / Investor');
    } else if (mode === 'customer') {
      setTypeFilter('Customer');
    } else {
      setTypeFilter('All');
    }
    setStatusFilter('All');
    setPage(1);
  }, [mode]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(searchQuery.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [searchQuery]);

  useEffect(() => { setPage(1); }, [debouncedSearch]);

  const context = typeFilter === 'Stock / Investor' ? 'stock' : typeFilter === 'Customer' ? 'customer' : 'all';
  const status = statusFilter === 'In work' ? 'in_work'
    : statusFilter === 'Sold' ? 'sold'
      : statusFilter === 'Purchased' ? 'purchased'
        : statusFilter === 'Customer Vehicles' ? 'customer_vehicles' : 'all';
  const canRead = authStatus === 'authenticated' && Boolean(currentCompany) && hasCompanyBranchReadRole(user);
  const vehicleModuleOn = moduleQuery.isSuccess && moduleQuery.data.modules.some(
    (row) => row.code === 'vehicle_management' && row.state === 'enabled',
  );
  const garageModuleOn = moduleQuery.isSuccess && moduleQuery.data.modules.some(
    (row) => row.code === 'garage' && row.state === 'enabled',
  );

  const queryClient = useQueryClient();
  const [customerRegisterOpen, setCustomerRegisterOpen] = useState(false);
  const [regNumber, setRegNumber] = useState('');
  const [regModel, setRegModel] = useState('');
  const [regBranchId, setRegBranchId] = useState('');
  const [customerName, setCustomerName] = useState('');
  const [customerPhone, setCustomerPhone] = useState('');
  const [regImageFile, setRegImageFile] = useState<File | null>(null);
  const [registerError, setRegisterError] = useState<string | null>(null);
  const [registerSuccess, setRegisterSuccess] = useState<string | null>(null);
  const [partialCreatedVehicle, setPartialCreatedVehicle] = useState<{ id: string; branch_id: string; registration: string } | null>(null);
  const [selectedCustomerVehicle, setSelectedCustomerVehicle] = useState<VehicleRegisterRow | null>(null);

  const isCompanyWideManager = Boolean(
    currentCompany?.company_wide_roles.includes('owner') ||
      currentCompany?.company_wide_roles.includes('accountant')
  );
  const branchesQuery = useQuery({
    queryKey: ['companies', user?.id ?? null, currentCompany?.id ?? null, 'branches', 'all'] as const,
    queryFn: async ({ signal }) => {
      const all: Array<{ id: string; name: string }> = [];
      let p = 1;
      while (true) {
        const res =
          isCompanyWideManager && typeof authApi.phase5Branches === 'function'
            ? await authApi.phase5Branches(currentCompany!.id, p, signal)
            : await authApi.branches(currentCompany!.id, p, signal);
        all.push(...res.results);
        if (!res.next) break;
        p += 1;
      }
      return { results: all };
    },
    enabled: Boolean(currentCompany?.id) && mode === 'customer',
    retry: false,
  });
  const branches = branchesQuery.data?.results ?? currentCompany?.branches ?? [];

  const registerCustomerMutation = useMutation({
    mutationFn: async () => {
      if (!currentCompany || !user) throw new Error('Company and user session are required.');
      if (!garageModuleOn) throw new Error('Garage module must be enabled to register Customer Vehicles.');
      if (!regNumber.trim() || !regModel.trim() || !regBranchId) {
        throw new Error('Registration number, model, and branch are required.');
      }
      if (!customerName.trim() || !customerPhone.trim()) {
        throw new Error('Customer name and phone are required.');
      }
      const targetVehicle =
        partialCreatedVehicle ??
        (await phase5Api.createVehicle(currentCompany.id, user.id, {
          branch_id: regBranchId,
          registration: regNumber.trim().toUpperCase(),
          model: regModel.trim(),
          image: regImageFile,
        }));
      try {
        await garageApi.createJob(currentCompany.id, user.id, {
          vehicle_id: targetVehicle.id,
          branch_id: targetVehicle.branch_id,
          context: 'EXTERNAL_CUSTOMER',
          contact_name: customerName.trim(),
          contact_phone: customerPhone.trim(),
        });
      } catch (jobErr) {
        setPartialCreatedVehicle({
          id: targetVehicle.id,
          branch_id: targetVehicle.branch_id,
          registration: targetVehicle.registration,
        });
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'vehicle-management'] }),
          queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase5'] }),
        ]);
        const msg = jobErr instanceof Error ? jobErr.message : 'Garage job could not be created.';
        throw new Error(`Vehicle ${targetVehicle.registration} was registered, but creating the garage job failed: ${msg}`);
      }
      return targetVehicle;
    },
    onSuccess: async (created) => {
      if (currentCompany && user) {
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'vehicle-management'] }),
          queryClient.invalidateQueries({ queryKey: ['garage', user.id, currentCompany.id] }),
        ]);
      }
      setPartialCreatedVehicle(null);
      setCustomerRegisterOpen(false);
      setRegNumber('');
      setRegModel('');
      setCustomerName('');
      setCustomerPhone('');
      setRegImageFile(null);
      setRegisterError(null);
      setRegisterSuccess(`Customer vehicle ${created.registration} registered with active garage job.`);
    },
    onError: (err: unknown) => {
      setRegisterError(err instanceof Error ? err.message : 'Could not register customer vehicle.');
    },
  });

  const handleOpenRegister = () => {
    if (mode === 'customer') {
      setPartialCreatedVehicle(null);
      setRegisterSuccess(null);
      setRegBranchId(branches[0]?.id ?? '');
      setRegNumber('');
      setRegModel('');
      setCustomerName('');
      setCustomerPhone('');
      setRegImageFile(null);
      setRegisterError(null);
      setCustomerRegisterOpen(true);
      return;
    }
    onRegisterVehicle();
  };

  const handleOpenDetail = (row: VehicleRegisterRow) => {
    if (mode === 'customer') {
      setSelectedCustomerVehicle(row);
      return;
    }
    onViewVehicleDetail?.(row);
  };
  const investmentModuleOn = moduleQuery.isSuccess && moduleQuery.data.modules.some(
    (row) => row.code === 'investment' && row.state === 'enabled',
  );
  const investorsQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.investors(user.id, currentCompany.id, 1) : ['companies', 'unavailable', 'phase5', 'investors'],
    queryFn: async ({ signal }) => {
      if (!currentCompany) throw new Error('A Company is required.');
      let p = 1;
      let res = await phase5Api.investors(currentCompany.id, p, signal);
      const list = [...res.results];
      while (res.next) {
        res = await phase5Api.investors(currentCompany.id, ++p, signal);
        list.push(...res.results);
      }
      return list;
    },
    enabled: canRead && investmentModuleOn && mode !== 'customer',
    retry: false,
  });
  const activeInvestorFilter = investmentModuleOn && mode !== 'customer' && investorFilterId ? investorFilterId : undefined;
  const registerQuery = useQuery({
    queryKey: currentCompany && user
      ? queryKeys.phase5.vehicleRegister(user.id, currentCompany.id, page, debouncedSearch, context, status, activeInvestorFilter)
      : ['companies', 'unavailable', 'vehicle-management', 'register-summary'],
    queryFn: ({ signal }) => currentCompany
      ? phase5Api.vehicleRegister(currentCompany.id, {
        page, search: debouncedSearch || undefined, context, status, investorId: activeInvestorFilter,
      }, signal)
      : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && vehicleModuleOn,
    retry: false,
  });

  const kpiStatus = authStatus === 'loading' || moduleQuery.isLoading || (canRead && vehicleModuleOn && registerQuery.isPending)
    ? 'loading'
    : !canRead || moduleQuery.isError || !moduleQuery.isSuccess || !vehicleModuleOn || registerQuery.isError || !registerQuery.data
      ? 'unavailable'
      : 'ready';

  const stats = useMemo(() => {
    const summary = registerQuery.data?.summary;
    return {
      total: summary?.total ?? 0,
      stockCount: summary?.stock_count ?? 0,
      customerCount: summary?.customer_count ?? 0,
      stockTotalCost: summary?.stock_total_cost ?? null,
      inWork: summary?.in_work ?? 0,
      sold: summary?.sold ?? 0,
      purchased: summary?.purchased ?? 0,
      customerJobs: summary?.customer_jobs ?? 0,
      openCustomerJobs: summary?.open_customer_jobs ?? 0,
      completedCustomerJobs: summary?.completed_customer_jobs ?? 0,
      stockInWork: summary?.stock_in_work ?? 0,
      stockPurchased: summary?.stock_purchased ?? 0,
      stockSold: summary?.stock_sold ?? 0,
    };
  }, [registerQuery.data]);

  const displayedVehicles = useMemo(
    () => (registerQuery.data?.results ?? []).map(mapRegisterRow),
    [registerQuery.data?.results],
  );
  const displayCount = (value: number) => kpiStatus === 'ready' ? String(value) : kpiStatus === 'loading' ? '…' : 'Unavailable';
  const pageKpis: PageKpiItem[] = mode === 'customer' ? [
    { label: 'Customer Vehicles', value: String(stats.customerCount) },
    { label: 'Open Customer Jobs', value: String(stats.openCustomerJobs) },
    { label: 'Completed Customer Jobs', value: String(stats.completedCustomerJobs) },
  ] : [
    { label: 'Total Vehicles', value: String(stats.total) },
    { label: 'Unsold Vehicles', value: String(Math.max(0, stats.total - stats.sold)) },
    { label: 'Sold Vehicles', value: String(stats.sold) },
  ];

  const getStatusBadge = (status: VehicleStatus | 'Registered') => {
    switch (status) {
      case 'In work':
        return (
          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[8px] sm:text-[9px] font-bold bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300 border border-amber-200/60 shrink-0">
            <span className="w-1 h-1 rounded-full bg-amber-500 animate-pulse" />
            In work
          </span>
        );
      case 'Sold':
        return (
          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[8px] sm:text-[9px] font-bold bg-gray-100 text-gray-700 dark:bg-zinc-800 dark:text-gray-300 border border-gray-200/70 dark:border-zinc-700 shrink-0">
            Sold
          </span>
        );
      case 'Purchased':
        return (
          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[8px] sm:text-[9px] font-bold bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300 border border-blue-200/60 shrink-0">
            Purchased
          </span>
        );
      case 'Customer Vehicle':
      case 'In service':
      case 'Completed':
      default:
        return (
          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[8px] sm:text-[9px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300 border border-emerald-200/60 shrink-0">
            {status}
          </span>
        );
    }
  };

  // Header Titles based on mode
  const pageMeta = useMemo(() => {
    switch (mode) {
      case 'stock-investor':
        return {
          title: 'Stock / Investor Vehicles',
          subtitle: 'Vehicles acquired with investor capital for inventory and resale.',
          badge: 'Stock Register',
        };
      case 'customer':
        return {
          title: 'Customer Vehicles',
          subtitle: 'Vehicles registered for customer service, repairs, and garage jobs.',
          badge: 'Customer Intake',
        };
      case 'all':
      default:
        return {
          title: 'All Vehicles',
          subtitle: 'Company vehicle register with Branch, purchase and Garage context.',
          badge: 'Consolidated Register',
        };
    }
  }, [mode]);

  return (
    <div className="flex flex-col gap-2.5 sm:gap-3 animate-in fade-in duration-150">
      {/* 1. Header & Top Control Bar */}
      {mode === 'customer' ? (
        <div className="border-b border-[#f2ebe5] pb-2 dark:border-zinc-800">
          <h1 className="text-lg font-extrabold tracking-tight text-gray-950 dark:text-white sm:text-xl">
            {pageMeta.title}
          </h1>
          <p className="mt-0.5 text-[11px] font-medium text-gray-500 dark:text-gray-400">
            {pageMeta.subtitle}
          </p>
        </div>
      ) : (
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-2.5 pb-2 border-b border-[#f2ebe5] dark:border-zinc-800">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg sm:text-xl font-extrabold text-gray-950 dark:text-white tracking-tight">
                {pageMeta.title}
              </h1>
              <span className="hidden sm:inline-flex px-2 py-0.5 rounded-full bg-[var(--theme-primary-soft)] text-[var(--theme-primary)] text-[10px] font-bold border border-[var(--theme-primary-border)]">
                {pageMeta.badge}
              </span>
            </div>
            <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5 font-medium">
              {pageMeta.subtitle}
            </p>
          </div>

          {/* Right Action Bar: Filters + Search + Register Vehicle Button */}
          <div className="flex flex-wrap items-center gap-2">
            {/* Category Filter Pills */}
            <div className="flex items-center p-0.5 bg-gray-100/80 dark:bg-zinc-800/80 rounded-full border border-gray-200/60 dark:border-zinc-700 text-xs font-semibold">
              {(['All', 'Stock / Investor', 'Customer'] as const).map((type) => {
                const isActive = typeFilter === type;
                return (
                  <button
                    key={type}
                    onClick={() => {
                      setTypeFilter(type);
                      setStatusFilter('All');
                      setPage(1);
                      if (onSelectRoute) {
                        if (type === 'Stock / Investor') onSelectRoute('Stock / Investor');
                        else if (type === 'Customer') onSelectRoute('Customer Vehicles');
                        else onSelectRoute('All Vehicles');
                      }
                    }}
                    className={`px-2.5 sm:px-3 py-1 rounded-full text-[10px] sm:text-[11px] font-bold transition-all cursor-pointer ${
                      isActive
                        ? 'bg-black text-white shadow-xs dark:bg-white dark:text-black'
                        : 'text-gray-600 dark:text-gray-400 hover:text-black dark:hover:text-white'
                    }`}
                  >
                    {type === 'Stock / Investor' ? 'Stock' : type === 'Customer' ? 'Customer' : 'All'}
                  </button>
                );
              })}
            </div>

            {/* Search Box */}
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-gray-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                maxLength={80}
                placeholder="Search registration, model..."
                value={searchQuery}
                onChange={(e) => { setSearchQuery(e.target.value); setPage(1); }}
                className="pl-8 pr-3 py-1 rounded-full bg-white dark:bg-zinc-800/80 border border-gray-200/80 dark:border-zinc-700 text-[11px] font-medium text-gray-900 dark:text-white placeholder-gray-400 focus:outline-none focus:ring-1 focus:ring-[var(--theme-primary-border)] focus:border-[var(--theme-primary)] w-36 sm:w-44 shadow-2xs transition"
              />
            </div>

            {/* Investor Filter */}
            {investmentModuleOn && (investorsQuery.data?.length ?? 0) > 0 && (
              <select
                aria-label="Filter by Investor"
                value={investorFilterId}
                onChange={(e) => { setInvestorFilterId(e.target.value); setPage(1); }}
                className="py-1 px-2.5 rounded-full bg-white dark:bg-zinc-800/80 border border-gray-200/80 dark:border-zinc-700 text-[11px] font-semibold text-gray-800 dark:text-white focus:outline-none focus:ring-1 focus:ring-[var(--theme-primary-border)]"
              >
                <option value="">All Investors</option>
                {(investorsQuery.data ?? []).filter((inv) => inv.is_active).map((inv) => (
                  <option key={inv.id} value={inv.id}>{inv.name}</option>
                ))}
              </select>
            )}

            {/* View Mode Toggle */}
            <EntityViewToggle value={viewMode} onChange={setViewMode} />

            {/* + Register Vehicle */}
            {canPresentWriteActions && <button
              onClick={handleOpenRegister}
              disabled={!canRead || !vehicleModuleOn}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[#18181b] hover:bg-black text-white text-xs font-bold shadow-xs transition-all cursor-pointer active:scale-95 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Plus className="w-3.5 h-3.5 text-[var(--theme-primary)]" />
              <span>Register Vehicle</span>
            </button>}
          </div>
        </div>
      )}

      <PageKpiRow items={pageKpis} status={kpiStatus} />

      {registerSuccess && (
        <div
          role="status"
          className="fixed right-4 top-4 z-50 flex max-w-xs items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/95 px-3 py-2 text-[11px] font-semibold text-emerald-800 shadow-lg backdrop-blur-sm dark:border-emerald-800 dark:bg-emerald-950/90 dark:text-emerald-200"
        >
          <span className="min-w-0 flex-1 leading-snug">{registerSuccess}</span>
          <button type="button" onClick={() => setRegisterSuccess(null)} aria-label="Dismiss notification" className="shrink-0 text-emerald-700 hover:text-emerald-950 dark:text-emerald-300 cursor-pointer"><X className="w-3.5 h-3.5" /></button>
        </div>
      )}

      {mode === 'customer' && (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-1 flex-wrap items-center gap-2">
            <label className="relative min-w-[190px] flex-1 sm:max-w-xs">
              <span className="sr-only">Search vehicles</span>
              <input
                type="text"
                maxLength={80}
                placeholder="Search registration or model"
                value={searchQuery}
                onChange={(e) => { setSearchQuery(e.target.value); setPage(1); }}
                className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              />
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <EntityViewToggle value={viewMode} onChange={setViewMode} />
            {canPresentWriteActions && (
              <button
                type="button"
                onClick={handleOpenRegister}
                disabled={!canRead || !vehicleModuleOn || !garageModuleOn}
                className="inline-flex h-9 items-center justify-center gap-1 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" /> Register Vehicle
              </button>
            )}
          </div>
        </div>
      )}

      {/* 2. Main Two-Zone Layout: Vehicle Cards (Left) + Vehicle Summary Panel (Right) */}
      <div className="flex flex-col lg:flex-row items-start gap-3.5 sm:gap-4">
        {/* Left Area: Responsive Compact Vehicle Card Grid (~50% visual size, 4-5 per row on desktop) */}
        <div className="flex-1 min-w-0 w-full">
          {kpiStatus === 'loading' ? (
            <div role="status" className="rounded-[18px] border border-[var(--theme-card-border)] bg-[var(--theme-card-bg)] p-8 text-center text-xs text-gray-500 dark:border-zinc-700/60 dark:bg-zinc-800/70">
              Loading Vehicle records…
            </div>
          ) : kpiStatus === 'unavailable' ? (
            <div className="rounded-[18px] border border-[var(--theme-card-border)] bg-[var(--theme-card-bg)] p-6 text-center text-xs text-gray-600 dark:border-zinc-700/60 dark:bg-zinc-800/70">
              <p role="alert" className="text-red-700 dark:text-red-300">
                {!canRead || moduleQuery.isError || !vehicleModuleOn
                  ? 'Vehicle data is unavailable for this account or module.'
                  : 'Vehicle records could not be loaded.'}
              </p>
              {registerQuery.isError && <button type="button" onClick={() => void registerQuery.refetch()} className="mt-2 font-bold text-[var(--theme-primary)] hover:underline">Retry</button>}
            </div>
          ) : displayedVehicles.length > 0 ? (
            viewMode === 'cards' ? (
              <div className={ENTITY_CARD_GRID_CLASS}>
                {displayedVehicles.map((veh) => {
                  return (
                    <div
                      key={veh.id}
                      className="flex flex-col rounded-lg border border-[#e5ddd4] bg-white p-2 shadow-2xs transition hover:border-[#dfd4c8] hover:shadow-md dark:border-zinc-800 dark:bg-zinc-950/60 dark:hover:border-zinc-700 group"
                    >
                      {/* Top 4:3 Media / Image Slot */}
                      <button
                        type="button"
                        onClick={() => handleOpenDetail(veh.source)}
                        className="flex flex-1 flex-col text-left cursor-pointer"
                      >
                        <VehicleImageSlot
                          imageUrl={veh.source.image_url}
                          alt={`${veh.number} ${veh.model}`}
                          size="card"
                          topLeftBadge={(
                            <span className="rounded-full bg-white/95 px-2 py-0.5 text-[9px] font-bold text-gray-800 shadow-xs dark:bg-zinc-900/95 dark:text-gray-100">
                              {veh.type === 'Stock / Investor' ? 'Stock' : veh.type}
                            </span>
                          )}
                          topRightBadge={(
                            <span className="inline-flex max-w-[110px] items-center gap-0.5 rounded-full bg-white/95 px-2 py-0.5 text-[9px] font-semibold text-gray-600 shadow-xs dark:bg-zinc-900/95 dark:text-gray-300">
                              <MapPin className="h-2.5 w-2.5 shrink-0 text-gray-400" />
                              <span className="truncate">{veh.branchName}</span>
                            </span>
                          )}
                        />

                        {/* Primary Title + Status */}
                        <div className="mt-2 flex items-baseline justify-between gap-1.5 px-0.5">
                          <h2 className="truncate text-xs font-extrabold tracking-tight text-gray-950 dark:text-white">
                            {veh.number}
                          </h2>
                          <div className="flex shrink-0 items-center gap-1">
                            {veh.status === 'Sold' && salePaymentBadge(veh.source.sale_payment_status)}
                            {getStatusBadge(veh.status)}
                          </div>
                        </div>

                        {/* Model & Source Subtitle */}
                        <div className="mt-0.5 truncate px-0.5 text-[11px] font-semibold text-gray-700 dark:text-gray-300">
                          {veh.model}
                        </div>
                        <div className="mt-0.5 flex items-center gap-1 px-0.5 text-[10px] text-gray-500 dark:text-gray-400">
                          <User className="h-2.5 w-2.5 shrink-0 text-gray-400" />
                          <span className="truncate">{veh.person}</span>
                          <span className="opacity-60">·</span>
                          <span className="shrink-0 opacity-75">{veh.personLabel}</span>
                        </div>
                      </button>

                      {/* Bottom Action / Total Cost Row */}
                      <div className="mt-2 flex items-center justify-between gap-1.5 border-t border-[#f0eae4] pt-2 px-0.5 dark:border-zinc-800">
                        <div>
                          <div className="text-[8px] font-semibold uppercase tracking-wider text-gray-400 dark:text-gray-500">
                            {veh.type === 'Customer' && veh.source.customer_charge_total !== null ? 'Charge / Due' : 'Total Cost'}
                          </div>
                          <div className="text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                            {veh.type === 'Customer' && veh.source.customer_charge_total !== null
                              ? `${formatApiMoney(veh.source.customer_charge_total)} · Due ${veh.source.customer_outstanding_total === null ? '—' : formatApiMoney(veh.source.customer_outstanding_total)}`
                              : veh.financialAvailable
                                ? formatApiMoney(veh.totalCost)
                                : 'Unavailable'}
                          </div>
                        </div>

                        <button
                          type="button"
                          onClick={() => handleOpenDetail(veh.source)}
                          title="View details"
                          className="flex items-center gap-0.5 rounded-lg border border-[#e2d8ce] px-2 py-1 text-[10px] font-bold text-gray-700 transition hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                        >
                          <span>Details</span>
                          <ExternalLink className="h-2.5 w-2.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <LockedTableShell>
                <table className="w-full border-collapse text-left text-xs">
                  <thead className={LOCKED_TABLE_THEAD_CLASS}>
                    <tr>
                      <th className="px-3.5 py-2">Vehicle</th>
                      <th className="px-3 py-2">Type / Status</th>
                      <th className="px-3 py-2">Branch / Source</th>
                      <th className="px-3 py-2 text-right">Purchase</th>
                      <th className="px-3 py-2 text-right">Total Cost</th>
                      <th className="px-3 py-2 text-right">Customer</th>
                      <th className="px-3.5 py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                    {displayedVehicles.map((veh) => (
                      <tr key={veh.id} className="hover:bg-[var(--theme-primary-subtle)]">
                        <td className="px-3.5 py-2">
                          <button
                            type="button"
                            onClick={() => handleOpenDetail(veh.source)}
                            className="flex items-center gap-2.5 text-left cursor-pointer"
                          >
                            <div
                              aria-hidden="true"
                              className="flex h-9 w-12 shrink-0 items-center justify-center rounded-md border border-dashed border-[#dfd4c8] bg-[#faf7f4] text-gray-300 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-600"
                            >
                              <Car className="h-3.5 w-3.5" />
                            </div>
                            <div className="min-w-0">
                              <h2 className="truncate text-xs font-extrabold tracking-tight text-gray-950 dark:text-white">
                                {veh.number}
                              </h2>
                              <div className="truncate text-[11px] font-medium text-gray-600 dark:text-gray-300">
                                {veh.model}
                              </div>
                            </div>
                          </button>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2">
                          <div className="flex items-center gap-1">
                            <span className="rounded-full border border-[#e2d8ce] bg-[#faf7f4] px-2 py-0.5 text-[9px] font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300">
                              {veh.type === 'Stock / Investor' ? 'Stock' : veh.type}
                            </span>
                            {getStatusBadge(veh.status)}
                            {veh.status === 'Sold' && salePaymentBadge(veh.source.sale_payment_status)}
                          </div>
                        </td>
                        <td className="px-3 py-2 text-[11px] text-gray-600 dark:text-gray-300">
                          <div className="inline-flex items-center gap-1">
                            <MapPin className="h-2.5 w-2.5 text-gray-400" />
                            <span>{veh.branchName}</span>
                          </div>
                          <div className="mt-0.5 text-[10px] text-gray-500">
                            {veh.personLabel}: {veh.person}
                            {veh.source.customer_phone ? ` · ${veh.source.customer_phone}` : ''}
                            {veh.source.customer_job_count > 0 ? ` · ${veh.source.customer_job_count} jobs` : ''}
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-right font-semibold tabular-nums text-gray-800 dark:text-gray-200">
                          {veh.source.purchase_cost !== null ? formatApiMoney(veh.source.purchase_cost) : '—'}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-right font-extrabold tabular-nums text-gray-950 dark:text-white">
                          {veh.financialAvailable ? formatApiMoney(veh.totalCost) : 'Unavailable'}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-right text-[11px] tabular-nums">
                          {veh.source.customer_charge_total !== null || veh.source.customer_outstanding_total !== null ? (
                            <div>
                              {veh.source.customer_charge_total !== null && (
                                <div className="font-semibold text-gray-800 dark:text-gray-200">Charge {formatApiMoney(veh.source.customer_charge_total)}</div>
                              )}
                              {veh.source.customer_outstanding_total !== null && (
                                <div className="text-[10px] font-bold text-[var(--theme-primary)]">Due {formatApiMoney(veh.source.customer_outstanding_total)}</div>
                              )}
                            </div>
                          ) : '—'}
                        </td>
                        <td className="whitespace-nowrap px-3.5 py-2 text-right">
                          <button
                            type="button"
                            onClick={() => handleOpenDetail(veh.source)}
                            title="View details"
                            className="inline-flex items-center gap-0.5 rounded-md border border-[#e2d8ce] px-2.5 py-1 text-[10px] font-bold text-gray-700 transition hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                          >
                            <span>Details</span>
                            <ExternalLink className="h-2.5 w-2.5" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </LockedTableShell>
            )
          ) : (
            /* Friendly Empty State */
            <div className="bg-[var(--theme-card-bg)] dark:bg-zinc-800/70 border border-[var(--theme-card-border)] dark:border-zinc-700/60 rounded-[18px] p-8 text-center flex flex-col items-center justify-center gap-2">
              <div className="w-10 h-10 rounded-full bg-[var(--theme-primary-soft)] text-[var(--theme-primary)] flex items-center justify-center">
                <Car className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-gray-900 dark:text-white">No vehicles found</h3>
              <p className="text-xs text-gray-500 dark:text-gray-400 max-w-sm">
                No vehicles matched your search or selected filter. Try adjusting your query or filter criteria.
              </p>
              <button
                onClick={() => {
                  setSearchQuery('');
                  setTypeFilter(mode === 'stock-investor' ? 'Stock / Investor' : mode === 'customer' ? 'Customer' : 'All');
                  setStatusFilter('All');
                  setInvestorFilterId('');
                  setPage(1);
                }}
                className="mt-2 text-xs font-bold text-[var(--theme-primary)] hover:underline cursor-pointer"
              >
                Reset filters
              </button>
            </div>
          )}
        </div>

        {/* Right Area: Vehicle Groups / Summary Panel (Compact & Mode-Aware) */}
        {mode !== 'customer' && <aside
          aria-label="Vehicle Groups Summary"
          className="w-full lg:w-64 xl:w-72 shrink-0 bg-[var(--theme-card-bg)] dark:bg-zinc-800/70 border border-[var(--theme-card-border)] dark:border-zinc-700/60 rounded-[20px] p-3.5 sm:p-4 flex flex-col gap-3.5 shadow-2xs"
        >
          {/* Panel Header */}
          <div className="flex items-center justify-between pb-2 border-b border-gray-100 dark:border-zinc-750">
            <div className="flex items-center gap-2">
              <Layers className="w-4 h-4 text-[var(--theme-primary)]" />
              <h2 className="text-xs sm:text-sm font-bold text-gray-950 dark:text-white">
                {mode === 'stock-investor' ? 'Stock Overview' : 'Vehicle Groups'}
              </h2>
            </div>
            <span className="w-5 h-5 rounded-full bg-gray-100 dark:bg-zinc-800 text-[10px] font-bold text-gray-600 dark:text-gray-300 flex items-center justify-center">
              {displayedVehicles.length}
            </span>
          </div>

          {/* Mode-Specific Highlight Card */}
          {mode === 'stock-investor' ? (
            <div className="bg-[var(--theme-primary-soft)] border border-[var(--theme-primary-border)] rounded-xl p-2.5 flex flex-col gap-1">
              <div className="flex items-center gap-1.5 text-[10px] font-bold text-[var(--theme-primary)]">
                <DollarSign className="w-3.5 h-3.5 text-[var(--theme-primary)]" />
                <span>Total Vehicle Cost</span>
              </div>
              <div className="text-base sm:text-lg font-black text-gray-950 dark:text-white">
                {kpiStatus === 'ready' ? formatApiMoney(stats.stockTotalCost) : displayCount(0)}
              </div>
              <div className="text-[10px] text-gray-500 dark:text-gray-400">
                Across {displayCount(stats.stockCount)} stock/inventory vehicles
              </div>
            </div>
          ) : null}

          {/* Ownership Breakdown Links */}
          <div className="flex flex-col gap-1.5">
            <div className="text-[9px] font-bold uppercase tracking-wider text-gray-400 dark:text-gray-500">
              By Ownership
            </div>

            {/* All Vehicles */}
            <button
              onClick={() => {
                setTypeFilter('All');
                setStatusFilter('All');
                setPage(1);
                if (onSelectRoute) onSelectRoute('All Vehicles');
              }}
              className={`w-full flex flex-col gap-1 p-2 rounded-xl text-left transition cursor-pointer ${
                typeFilter === 'All' && statusFilter === 'All'
                  ? 'bg-black text-white dark:bg-white dark:text-black shadow-xs'
                  : 'hover:bg-gray-100/70 dark:hover:bg-zinc-800/60 text-gray-800 dark:text-gray-200'
              }`}
            >
              <div className="flex items-center justify-between text-[11px] font-semibold">
                <span>All Vehicles</span>
                <span className="text-[10px] opacity-80">{displayCount(stats.total)} items</span>
              </div>
              <div className="w-full h-1 rounded-full bg-gray-200 dark:bg-zinc-700 overflow-hidden">
                <div className="h-full bg-[var(--theme-primary)] rounded-full" style={{ width: '100%' }} />
              </div>
            </button>

            {/* Stock / Investor */}
            <button
              onClick={() => {
                setTypeFilter('Stock / Investor');
                setStatusFilter('All');
                setPage(1);
                if (onSelectRoute) onSelectRoute('Stock / Investor');
              }}
              className={`w-full flex flex-col gap-1 p-2 rounded-xl text-left transition cursor-pointer ${
                typeFilter === 'Stock / Investor' && statusFilter === 'All'
                  ? 'bg-black text-white dark:bg-white dark:text-black shadow-xs'
                  : 'hover:bg-gray-100/70 dark:hover:bg-zinc-800/60 text-gray-800 dark:text-gray-200'
              }`}
            >
              <div className="flex items-center justify-between text-[11px] font-semibold">
                <span>Stock / Investor</span>
                <span className="text-[10px] opacity-80">{displayCount(stats.stockCount)} items</span>
              </div>
              <div className="w-full h-1 rounded-full bg-gray-200 dark:bg-zinc-700 overflow-hidden">
                <div
                  className="h-full bg-[var(--theme-primary)] rounded-full"
                  style={{
                    width: `${stats.total > 0 ? (stats.stockCount / stats.total) * 100 : 0}%`,
                  }}
                />
              </div>
            </button>

            {/* Customer Vehicles */}
            <button
              onClick={() => {
                setTypeFilter('Customer');
                setStatusFilter('All');
                setPage(1);
                if (onSelectRoute) onSelectRoute('Customer Vehicles');
              }}
              className={`w-full flex flex-col gap-1 p-2 rounded-xl text-left transition cursor-pointer ${
                typeFilter === 'Customer' && statusFilter === 'All'
                  ? 'bg-black text-white dark:bg-white dark:text-black shadow-xs'
                  : 'hover:bg-gray-100/70 dark:hover:bg-zinc-800/60 text-gray-800 dark:text-gray-200'
              }`}
            >
              <div className="flex items-center justify-between text-[11px] font-semibold">
                <span>Customer Vehicles</span>
                <span className="text-[10px] opacity-80">{displayCount(stats.customerCount)} items</span>
              </div>
              <div className="w-full h-1 rounded-full bg-gray-200 dark:bg-zinc-700 overflow-hidden">
                <div
                  className="h-full bg-emerald-500 rounded-full"
                  style={{
                    width: `${stats.total > 0 ? (stats.customerCount / stats.total) * 100 : 0}%`,
                  }}
                />
              </div>
            </button>
          </div>

          {/* Lifecycle Status Breakdown */}
          <div className="flex flex-col gap-1.5 pt-2 border-t border-gray-100 dark:border-zinc-750">
            <div className="text-[9px] font-bold uppercase tracking-wider text-gray-400 dark:text-gray-500">
              By Lifecycle Status
            </div>

            {/* In work */}
            <button
              onClick={() => { setStatusFilter((prev) => (prev === 'In work' ? 'All' : 'In work')); setPage(1); }}
              className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-xl text-[11px] font-semibold transition cursor-pointer ${
                statusFilter === 'In work'
                  ? 'bg-amber-50 text-amber-900 border border-amber-200 dark:bg-amber-950/40 dark:text-amber-200'
                  : 'hover:bg-gray-100/70 dark:hover:bg-zinc-800/60 text-gray-700 dark:text-gray-300'
              }`}
            >
              <div className="flex items-center gap-1.5">
                <span className="w-1.5 h-1.5 rounded-full bg-amber-500" />
                <span>In work</span>
              </div>
              <span className="text-[10px] font-bold">
                {displayCount(mode === 'stock-investor' ? stats.stockInWork : stats.inWork)}
              </span>
            </button>

            {/* Purchased */}
            <button
              onClick={() => { setStatusFilter((prev) => (prev === 'Purchased' ? 'All' : 'Purchased')); setPage(1); }}
              className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-xl text-[11px] font-semibold transition cursor-pointer ${
                statusFilter === 'Purchased'
                  ? 'bg-blue-50 text-blue-900 border border-blue-200 dark:bg-blue-950/40 dark:text-blue-200'
                  : 'hover:bg-gray-100/70 dark:hover:bg-zinc-800/60 text-gray-700 dark:text-gray-300'
              }`}
            >
              <div className="flex items-center gap-1.5">
                <span className="w-1.5 h-1.5 rounded-full bg-blue-500" />
                <span>Purchased</span>
              </div>
              <span className="text-[10px] font-bold">
                {displayCount(mode === 'stock-investor' ? stats.stockPurchased : stats.purchased)}
              </span>
            </button>

            {/* Sold */}
            <button
              onClick={() => { setStatusFilter((prev) => (prev === 'Sold' ? 'All' : 'Sold')); setPage(1); }}
              className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-xl text-[11px] font-semibold transition cursor-pointer ${
                statusFilter === 'Sold'
                  ? 'bg-gray-200 text-gray-900 border border-gray-300 dark:bg-zinc-800 dark:text-white'
                  : 'hover:bg-gray-100/70 dark:hover:bg-zinc-800/60 text-gray-700 dark:text-gray-300'
              }`}
            >
              <div className="flex items-center gap-1.5">
                <span className="w-1.5 h-1.5 rounded-full bg-gray-500" />
                <span>Sold</span>
              </div>
              <span className="text-[10px] font-bold">
                {displayCount(mode === 'stock-investor' ? stats.stockSold : stats.sold)}
              </span>
            </button>

            {/* Customer Service */}
            {mode !== 'stock-investor' && (
              <button
                onClick={() => {
                  setTypeFilter('Customer');
                  setStatusFilter('All');
                  setPage(1);
                }}
                className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-xl text-[11px] font-semibold transition cursor-pointer ${
                  typeFilter === 'Customer'
                    ? 'bg-emerald-50 text-emerald-900 border border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-200'
                    : 'hover:bg-gray-100/70 dark:hover:bg-zinc-800/60 text-gray-700 dark:text-gray-300'
                }`}
              >
                <div className="flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                  <span>Customer Service</span>
                </div>
                <span className="text-[10px] font-bold">{displayCount(stats.customerCount)}</span>
              </button>
            )}
          </div>

          {/* Bottom Counter */}
          <div className="pt-2.5 border-t border-gray-100 dark:border-zinc-750 text-[11px] font-bold text-gray-900 dark:text-white flex items-baseline gap-1.5">
            <span className="text-lg font-extrabold text-[var(--theme-primary)]">
              {kpiStatus === 'ready' ? registerQuery.data?.count ?? 0 : kpiStatus === 'loading' ? '…' : 'Unavailable'}
            </span>
            <span className="text-gray-500 dark:text-gray-400 font-medium">
              vehicles listed in view
            </span>
          </div>
        </aside>}
      </div>

      {customerRegisterOpen && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !registerCustomerMutation.isPending) {
              setCustomerRegisterOpen(false);
            }
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Register customer vehicle"
            className="w-full max-w-lg rounded-2xl border border-[#eee6de] bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
          >
            <div className="mb-4 flex items-center justify-between border-b border-[#f0e7df] pb-3 dark:border-zinc-800">
              <div>
                <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">Register customer vehicle</h2>
                <p className="mt-0.5 text-[11px] text-gray-500">
                  Registers the vehicle and opens an external customer garage job.
                </p>
              </div>
              <button
                type="button"
                aria-label="Close register customer vehicle modal"
                disabled={registerCustomerMutation.isPending}
                onClick={() => setCustomerRegisterOpen(false)}
                className="rounded-full p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                if (!regNumber.trim() || !regModel.trim() || !regBranchId || !customerName.trim()) {
                  setRegisterError('Registration, model, branch and customer name are required.');
                  return;
                }
                setRegisterError(null);
                registerCustomerMutation.mutate();
              }}
              className="space-y-3"
            >
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="cust-veh-reg" className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                    Registration *
                  </label>
                  <input
                    id="cust-veh-reg"
                    required
                    maxLength={40}
                    readOnly={Boolean(partialCreatedVehicle)}
                    value={regNumber}
                    onChange={(event) => setRegNumber(event.target.value.toUpperCase())}
                    placeholder="KL10AB1234"
                    className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs uppercase read-only:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white dark:read-only:bg-zinc-800"
                  />
                </div>
                <div>
                  <label htmlFor="cust-veh-model" className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                    Model / description *
                  </label>
                  <input
                    id="cust-veh-model"
                    required
                    maxLength={120}
                    readOnly={Boolean(partialCreatedVehicle)}
                    value={regModel}
                    onChange={(event) => setRegModel(event.target.value)}
                    placeholder="e.g. Swift 2022"
                    className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs read-only:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white dark:read-only:bg-zinc-800"
                  />
                </div>
                <div>
                  <label htmlFor="cust-veh-branch" className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                    Branch *
                  </label>
                  <select
                    id="cust-veh-branch"
                    required
                    disabled={Boolean(partialCreatedVehicle)}
                    value={regBranchId}
                    onChange={(event) => setRegBranchId(event.target.value)}
                    className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs disabled:opacity-60 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                  >
                    <option value="">Select…</option>
                    {branches.map((branch) => (
                      <option key={branch.id} value={branch.id}>{branch.name}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label htmlFor="cust-veh-name" className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                    Customer name *
                  </label>
                  <input
                    id="cust-veh-name"
                    required
                    maxLength={160}
                    value={customerName}
                    onChange={(event) => setCustomerName(event.target.value)}
                    placeholder="Customer full name"
                    className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor="cust-veh-phone" className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                    Customer phone
                  </label>
                  <input
                    id="cust-veh-phone"
                    maxLength={40}
                    value={customerPhone}
                    onChange={(event) => setCustomerPhone(event.target.value)}
                    placeholder="Optional"
                    className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                  />
                </div>
              </div>
              {!partialCreatedVehicle && (
                <VehicleImageUploadField
                  value={regImageFile}
                  onChange={(file) => setRegImageFile(file)}
                  disabled={registerCustomerMutation.isPending}
                />
              )}
              {registerError && (
                <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-2.5 text-xs text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300">
                  {registerError}
                </div>
              )}
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  disabled={registerCustomerMutation.isPending}
                  onClick={() => { setPartialCreatedVehicle(null); setCustomerRegisterOpen(false); }}
                  className="h-9 rounded-lg border border-[#e2d8ce] px-3.5 text-xs font-bold text-gray-700 dark:border-zinc-700 dark:text-gray-300 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={registerCustomerMutation.isPending}
                  className="h-9 rounded-lg bg-[#18181b] px-4 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                >
                  {registerCustomerMutation.isPending ? 'Saving…' : partialCreatedVehicle ? 'Retry creating job' : 'Save'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {selectedCustomerVehicle && (
        <div
          className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setSelectedCustomerVehicle(null);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Customer vehicle details"
            className="virms-glass-card w-full max-w-md rounded-2xl p-4 shadow-2xl"
          >
            <div className="mb-2.5 flex items-start justify-between gap-2 border-b border-[#efe7df]/70 pb-2 dark:border-zinc-800/70">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] font-extrabold uppercase tracking-wider text-[var(--theme-primary)]">
                    {t('veh.customerVehicle')}
                  </span>
                  <span className="rounded-full border border-[#ebe2d8] bg-white/80 px-2 py-0.5 text-[10px] font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200">
                    {selectedCustomerVehicle.customer_status === 'IN_SERVICE'
                      ? t('veh.inService')
                      : selectedCustomerVehicle.customer_status === 'COMPLETED'
                        ? t('veh.completed')
                        : (selectedCustomerVehicle.customer_status || selectedCustomerVehicle.status)}
                  </span>
                </div>
                <h2 className="mt-0.5 truncate text-sm font-extrabold text-gray-950 dark:text-white">
                  {selectedCustomerVehicle.registration} · {selectedCustomerVehicle.model}
                </h2>
                <p className="text-[11px] text-gray-500 dark:text-gray-400">{selectedCustomerVehicle.branch_name}</p>
              </div>
              <button
                type="button"
                aria-label="Close customer vehicle details"
                onClick={() => setSelectedCustomerVehicle(null)}
                className="rounded-full p-1 text-gray-500 hover:bg-gray-100/80 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="mb-2.5">
              <VehicleImageSlot
                imageUrl={selectedCustomerVehicle.image_url}
                alt={`${selectedCustomerVehicle.registration} ${selectedCustomerVehicle.model}`}
                size="card"
                interactive={false}
              />
            </div>
            <div className="grid grid-cols-3 gap-2 rounded-xl border border-[#efe7df]/70 bg-white/60 px-2.5 py-2 text-xs dark:border-zinc-800/70 dark:bg-zinc-950/40">
              <div className="min-w-0">
                <div className="text-[10px] text-gray-500">{t('veh.customer')}</div>
                <div className="truncate font-bold text-gray-900 dark:text-white">{selectedCustomerVehicle.customer_contact || selectedCustomerVehicle.person || '—'}</div>
              </div>
              <div className="min-w-0">
                <div className="text-[10px] text-gray-500">{t('veh.phone')}</div>
                <div className="truncate font-bold text-gray-900 dark:text-white">{selectedCustomerVehicle.customer_phone || '—'}</div>
              </div>
              <div className="min-w-0">
                <div className="text-[10px] text-gray-500">{t('veh.garageJobs')}</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white">{selectedCustomerVehicle.customer_job_count}</div>
              </div>
            </div>
            <div className="mt-2 grid grid-cols-2 gap-1.5 text-xs sm:grid-cols-4">
              <div className="rounded-xl border border-[#efe7df]/70 bg-white/60 px-2.5 py-1.5 dark:border-zinc-800/70 dark:bg-zinc-950/40">
                <div className="text-[10px] text-gray-500">{t('veh.totalCost')}</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white">{selectedCustomerVehicle.financial_available ? formatApiMoney(selectedCustomerVehicle.total_cost) : t('common.unavailable')}</div>
              </div>
              <div className="rounded-xl border border-[#efe7df]/70 bg-white/60 px-2.5 py-1.5 dark:border-zinc-800/70 dark:bg-zinc-950/40">
                <div className="text-[10px] text-gray-500">{t('veh.customerCharge')}</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white">{selectedCustomerVehicle.customer_charge_total === null ? '—' : formatApiMoney(selectedCustomerVehicle.customer_charge_total)}</div>
              </div>
              <div className="rounded-xl border border-[#efe7df]/70 bg-white/60 px-2.5 py-1.5 dark:border-zinc-800/70 dark:bg-zinc-950/40">
                <div className="text-[10px] text-gray-500">{t('veh.received')}</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white">{selectedCustomerVehicle.customer_received_total === null ? '—' : formatApiMoney(selectedCustomerVehicle.customer_received_total)}</div>
              </div>
              <div className="rounded-xl border border-[#efe7df]/70 bg-white/60 px-2.5 py-1.5 dark:border-zinc-800/70 dark:bg-zinc-950/40">
                <div className="text-[10px] text-gray-500">{t('veh.outstanding')}</div>
                <div className="font-bold tabular-nums text-[var(--theme-primary)]">{selectedCustomerVehicle.customer_outstanding_total === null ? '—' : formatApiMoney(selectedCustomerVehicle.customer_outstanding_total)}</div>
              </div>
            </div>
            {onSelectRoute && (
              <div className="mt-4 flex justify-end border-t border-[#f0e7df] pt-3 dark:border-zinc-800">
                <button
                  type="button"
                  onClick={() => {
                    setSelectedCustomerVehicle(null);
                    onSelectRoute('Garage Jobs');
                  }}
                  className="inline-flex h-8 items-center gap-1.5 rounded-full bg-[#18181b] px-4 text-xs font-bold text-white hover:opacity-90 dark:bg-white dark:text-black cursor-pointer"
                >
                  {t('veh.openGarageJobs')}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {kpiStatus === 'ready' && (registerQuery.data?.previous || registerQuery.data?.next) && (
        <div className="flex items-center justify-end gap-2 text-xs">
          <span className="mr-1 text-gray-500">Page {page} of {Math.max(1, Math.ceil((registerQuery.data?.count ?? 0) / 20))}</span>
          <button type="button" disabled={!registerQuery.data?.previous} onClick={() => setPage((current) => Math.max(1, current - 1))} className="inline-flex h-8 items-center gap-1 rounded-lg border border-gray-200 px-2.5 font-semibold disabled:opacity-40 dark:border-zinc-700">
            Previous
          </button>
          <button type="button" disabled={!registerQuery.data?.next} onClick={() => setPage((current) => current + 1)} className="inline-flex h-8 items-center gap-1 rounded-lg border border-gray-200 px-2.5 font-semibold disabled:opacity-40 dark:border-zinc-700">
            Next
          </button>
        </div>
      )}
    </div>
  );
};

export const VehiclesPageView = AllVehiclesView;
