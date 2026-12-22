import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowRight,
  Building2,
  CalendarCheck2,
  Car,
  CheckCircle2,
  Lock,
  Package,
  Plus,
  Receipt,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Wrench,
  Users,
  Clock,
  X,
  Zap,
} from 'lucide-react';
import { useAuth } from '../../auth/AuthContext';
import { useCanPresentBusinessWriteActions } from '../../auth/RolePresentationContext';
import { accountingAccounts, accountingCategories, accountingEvents, accountingMutation } from '../../api/accountingApi';
import { authApi } from '../../api/authApi';
import { ApiError } from '../../api/apiError';
import { garageApi } from '../../api/garageApi';
import { useCreateInventoryProduct, useInventoryProducts, useRecordStockIn } from '../../api/inventoryQueries';
import { phase5Api, phase5Mutation } from '../../api/phase5Api';
import { useCompanyModuleStates, hasCompanyBranchReadRole } from '../../api/queries';
import { queryKeys } from '../../api/queryKeys';
import type { CompanyModuleCode } from '../../api/types';
import { GarageNewJob } from './GarageNewJob';
import { VehicleWorkModal } from './VehicleWorkModal';
import { OvertimeModal } from './OvertimeModal';
import { ManualAttendanceModal } from './ManualAttendanceModal';
import {
  EMPTY_INVENTORY_ATTACHMENT,
  InventoryAttachmentSection,
  InventoryAttachmentState,
} from './InventoryAttachmentSection';
import { SmartCategorySelect } from './SmartCategorySelect';
import { GlassSelect } from './GlassSelect';
import { isFutureIstDateTime, istDateTimeLocal, istLocalToIso } from '../../utils/istDate';
import { formatPaiseDecimal, parseStrictPaise } from '../../utils/money';

type PoolKey = 'investor' | 'company' | 'inventory';

type EntryActionId =
  | 'fund_credit'
  | 'register_vehicle'
  | 'vehicle_expense'
  | 'pay_seller'
  | 'confirm_sale'
  | 'buyer_receipt'
  | 'return_principal'
  | 'customer_vehicle'
  | 'garage_job'
  | 'garage_charge'
  | 'garage_cost'
  | 'garage_receipt'
  | 'labour_payment'
  | 'company_income'
  | 'company_expense'
  | 'account_transfer'
  | 'add_product'
  | 'stock_in';

interface EntryActionSpec {
  id: EntryActionId;
  pool: PoolKey;
  title: string;
  subtitle: string;
  badge: string;
  keywords: string[];
}

const ENTRY_ACTIONS: EntryActionSpec[] = [
  // Investor & Vehicle Pool
  {
    id: 'fund_credit',
    pool: 'investor',
    title: 'Fund Added · Investor Credit',
    subtitle: 'Record money received from an Investor into Cash/Bank.',
    badge: 'IN · Investor',
    keywords: ['fund added', 'credit', 'investor', 'capital', 'in'],
  },
  {
    id: 'register_vehicle',
    pool: 'investor',
    title: 'Register Vehicle + Purchase',
    subtitle: 'Add a new Stock vehicle, purchase cost, seller & funding split.',
    badge: 'OUT · Purchase',
    keywords: ['vehicle', 'purchase', 'register', 'vandi', 'buy', 'stock'],
  },
  {
    id: 'vehicle_expense',
    pool: 'investor',
    title: 'Vehicle Expense (Repair / Parts)',
    subtitle: 'Denting, painting, tyres, lights, transport or inventory parts.',
    badge: 'OUT · Expense',
    keywords: ['expense', 'repair', 'denting', 'painting', 'tyre', 'parts', 'chelav'],
  },
  {
    id: 'pay_seller',
    pool: 'investor',
    title: 'Pay Seller Installment',
    subtitle: 'Pay pending balance to a vehicle seller.',
    badge: 'OUT · Seller',
    keywords: ['seller', 'pay', 'installment', 'payable', 'balance'],
  },
  {
    id: 'confirm_sale',
    pool: 'investor',
    title: 'Confirm Vehicle Sale',
    subtitle: 'Record buyer details, sale price & optional initial receipt.',
    badge: 'SALE · Vehicle',
    keywords: ['sale', 'sell', 'vikkan', 'confirm sale', 'buyer'],
  },
  {
    id: 'buyer_receipt',
    pool: 'investor',
    title: 'Buyer Received · Sale Receipt',
    subtitle: 'Collect pending sale balance from a vehicle buyer.',
    badge: 'IN · Collection',
    keywords: ['buyer received', 'receipt', 'collection', 'due', 'receivable'],
  },
  {
    id: 'return_principal',
    pool: 'investor',
    title: 'Return Unused Principal',
    subtitle: 'Return unallocated capital back to an Investor.',
    badge: 'OUT · Principal',
    keywords: ['return principal', 'investor', 'refund', 'capital'],
  },

  // Company & Garage Pool
  {
    id: 'customer_vehicle',
    pool: 'company',
    title: 'Register Customer Vehicle',
    subtitle: 'Register a customer vehicle and open it directly in Customer Vehicles.',
    badge: 'Customer',
    keywords: ['customer vehicle', 'service', 'client', 'vandi'],
  },
  {
    id: 'garage_job',
    pool: 'company',
    title: 'New Garage Job Card',
    subtitle: 'Start a repair / service job for Stock or External Customer.',
    badge: 'Garage Job',
    keywords: ['garage job', 'job card', 'work order', 'service'],
  },
  {
    id: 'garage_cost',
    pool: 'company',
    title: 'Garage Job Cost / Material',
    subtitle: 'Add direct cost or inventory spares to an open customer job.',
    badge: 'Job Cost',
    keywords: ['job cost', 'garage cost', 'spares', 'material', 'voucher'],
  },
  {
    id: 'garage_charge',
    pool: 'company',
    title: 'Set / Update Garage Charge',
    subtitle: 'Set or adjust the customer billing charge for a garage job.',
    badge: 'Billing · Charge',
    keywords: ['charge', 'billing', 'garage charge', 'estimate', 'bill'],
  },
  {
    id: 'garage_receipt',
    pool: 'company',
    title: 'Garage Customer Receipt',
    subtitle: 'Collect payment from customer for a billed garage job.',
    badge: 'IN · Garage',
    keywords: ['garage receipt', 'bill', 'customer collection'],
  },
  {
    id: 'labour_payment',
    pool: 'company',
    title: 'Labour / Mechanic Payment',
    subtitle: 'Record wage / advance paid to workshop staff.',
    badge: 'OUT · Labour',
    keywords: ['labour', 'mechanic', 'salary', 'wage', 'staff'],
  },
  {
    id: 'company_income',
    pool: 'company',
    title: 'Company Income',
    subtitle: 'Record non-vehicle company income with searchable category.',
    badge: 'IN · Company',
    keywords: ['company income', 'income', 'other income'],
  },
  {
    id: 'company_expense',
    pool: 'company',
    title: 'Company Expense (Rent / Bills)',
    subtitle: 'Record rent, electricity, salaries or workshop expenses.',
    badge: 'OUT · Company',
    keywords: ['company expense', 'rent', 'salary', 'electricity', 'bill'],
  },
  {
    id: 'account_transfer',
    pool: 'company',
    title: 'Account Transfer (Cash ↔ Bank)',
    subtitle: 'Move money between Cash and Bank accounts.',
    badge: 'Transfer',
    keywords: ['transfer', 'cash', 'bank', 'contra'],
  },

  // Shared Inventory Pool
  {
    id: 'add_product',
    pool: 'inventory',
    title: 'Add Inventory Product',
    subtitle: 'Add shared parts/supplies usable in both Vehicle & Garage pools.',
    badge: 'Inventory · New',
    keywords: ['product', 'item', 'inventory', 'parts', 'spare', 'sku'],
  },
  {
    id: 'stock_in',
    pool: 'inventory',
    title: 'Stock In (Add Stock Qty)',
    subtitle: 'Increase stock quantity and update purchase/retail prices.',
    badge: 'Inventory · IN',
    keywords: ['stock in', 'purchase stock', 'inventory', 'refill', 'qty'],
  },
];

const INVENTORY_UNITS = ['pcs', 'ltr', 'set', 'box', 'kg', 'mtr', 'pair', 'pack'] as const;

function localDateTime(): string {
  return istDateTimeLocal();
}

function toIso(value: string): string {
  return istLocalToIso(value);
}

function isFutureDateTime(value?: string): boolean {
  return isFutureIstDateTime(value);
}

function formatMoney(value: string | number | null | undefined): string {
  const num = Number(value ?? 0);
  if (!Number.isFinite(num)) return String(value ?? '0.00');
  return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2 }).format(num);
}

function formatDate(value?: string | null): string {
  if (!value) return '—';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(parsed);
}

function extractError(error: unknown): string {
  if (error instanceof ApiError) {
    const fieldMsgs = Object.values(error.fieldErrors).flat().filter(Boolean);
    if (fieldMsgs.length > 0) return fieldMsgs.join(' ');
    return error.message;
  }
  return error instanceof Error ? error.message : 'Request failed. Please verify the inputs.';
}

export interface QuickEntryHubViewProps {
  onNavigateRoute: (routeKey: string, vehicleId?: string) => void;
  onSuccess?: (title: string, message?: string) => void;
}

export const QuickEntryHubView: React.FC<QuickEntryHubViewProps> = ({
  onNavigateRoute,
  onSuccess,
}) => {
  const { user, currentCompany } = useAuth();
  const canPresentWriteActions = useCanPresentBusinessWriteActions();
  const queryClient = useQueryClient();
  const companyId = currentCompany?.id ?? '';
  const userId = user?.id ?? '';
  const canRead = Boolean(user && currentCompany && hasCompanyBranchReadRole(user));
  const companyAccountant = Boolean(currentCompany?.company_wide_roles?.includes('accountant'));

  const [pool, setPool] = useState<PoolKey>('investor');
  const [actionId, setActionId] = useState<EntryActionId>('fund_credit');
  const [searchText, setSearchText] = useState('');
  const [vehicleWorkOpen, setVehicleWorkOpen] = useState(false);
  const [overtimeOpen, setOvertimeOpen] = useState(false);
  const [attendanceOpen, setAttendanceOpen] = useState(false);
  const [mobileMore, setMobileMore] = useState(false);
  const [mobileOptionalOpen, setMobileOptionalOpen] = useState(false);
  const [mobileChoice, setMobileChoice] = useState<'vehicle' | 'expense' | 'view' | null>(null);
  const [mobileFormOpen, setMobileFormOpen] = useState(false);
  const [keepOpenAfterSave, setKeepOpenAfterSave] = useState(false);
  const [extraExpenseRows, setExtraExpenseRows] = useState<
    Array<{ id: string; category_id: string; amount: string; description: string }>
  >([]);
  const [partialCustomerVehicle, setPartialCustomerVehicle] = useState<{
    id: string;
    branch_id: string;
    registration: string;
  } | null>(null);
  const [mobile, setMobile] = useState(() => typeof window !== 'undefined' && window.innerWidth < 640);
  const [jobBusy, setJobBusy] = useState(false);
  const mobileDialog = useRef<HTMLDivElement>(null);
  const mobileClose = useRef<HTMLButtonElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const recentStorageKey = userId && companyId ? `virms:quick-recent:${userId}:${companyId}` : '';
  const defaultsStorageKey = userId && companyId ? `virms:quick-defaults:${userId}:${companyId}` : '';
  const [recentActions, setRecentActions] = useState<EntryActionId[]>(() => {
    try {
      if (!userId || !companyId) return [];
      const raw = window.sessionStorage.getItem(`virms:quick-recent:${userId}:${companyId}`);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed.slice(0, 3) : [];
    } catch {
      return [];
    }
  });
  useEffect(() => {
    const resize = () => setMobile(window.innerWidth < 640);
    window.addEventListener('resize', resize);
    return () => window.removeEventListener('resize', resize);
  }, []);
  useEffect(() => {
    const onGlobalKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const isTyping = target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName);
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setMobileMore(true);
        window.setTimeout(() => searchInputRef.current?.focus(), 0);
        return;
      }
      if (!isTyping && !mobileFormOpen && !vehicleWorkOpen && !overtimeOpen && !attendanceOpen && event.key === '/') {
        event.preventDefault();
        setMobileMore(true);
        window.setTimeout(() => searchInputRef.current?.focus(), 0);
      }
    };
    window.addEventListener('keydown', onGlobalKey);
    return () => window.removeEventListener('keydown', onGlobalKey);
  }, [mobileFormOpen, vehicleWorkOpen, overtimeOpen, attendanceOpen]);
  useEffect(() => {
    if (!mobileFormOpen) return;
    const previous = document.activeElement as HTMLElement | null;
    mobileClose.current?.focus();
    return () => previous?.focus();
  }, [mobileFormOpen]);
  const [form, setForm] = useState<Record<string, string>>(() => {
    let savedDefaults: { branch_id?: string; account_id?: string } = {};
    try {
      if (userId && companyId) {
        const raw = window.sessionStorage.getItem(`virms:quick-defaults:${userId}:${companyId}`);
        if (raw) savedDefaults = JSON.parse(raw) ?? {};
      }
    } catch {}
    return {
      ...(savedDefaults.branch_id ? { branch_id: savedDefaults.branch_id } : {}),
      ...(savedDefaults.account_id ? { account_id: savedDefaults.account_id } : {}),
      effective_at: localDateTime(),
      purchased_at: localDateTime(),
      sold_at: localDateTime(),
      unit: 'pcs',
      default_fitting_charge: '0.00',
      opening_stock: '0.00',
    };
  });
  const [invAttachment, setInvAttachment] = useState<InventoryAttachmentState>(EMPTY_INVENTORY_ATTACHMENT);
  const [statusBanner, setStatusBanner] = useState<{
    tone: 'success' | 'error';
    text: string;
    nextSteps?: Array<{ label: string; targetActionId: EntryActionId; prefill?: Record<string, string> }>;
  } | null>(null);
  const [inlineStaffOpen, setInlineStaffOpen] = useState(false);
  const [inlineStaffName, setInlineStaffName] = useState('');
  const [inlineStaffPhone, setInlineStaffPhone] = useState('');
  const [inlineStaffBusy, setInlineStaffBusy] = useState(false);
  const [inlineStaffError, setInlineStaffError] = useState<string | null>(null);
  const [inlineAccountOpen, setInlineAccountOpen] = useState(false);
  const [inlineAccountType, setInlineAccountType] = useState<'CASH' | 'BANK'>('CASH');
  const [inlineAccountLabel, setInlineAccountLabel] = useState('');
  const [inlineAccountBusy, setInlineAccountBusy] = useState(false);
  const [inlineAccountError, setInlineAccountError] = useState<string | null>(null);

  const moduleQuery = useCompanyModuleStates();
  const modulesMap = useMemo(
    () => new Map((moduleQuery.data?.modules ?? []).map((m) => [m.code, m.state])),
    [moduleQuery.data]
  );
  const moduleEnabled = (code: CompanyModuleCode) => modulesMap.get(code) === 'enabled';

  // Shared reference data
  const branchesQuery = useQuery({
    queryKey: companyId && userId ? queryKeys.phase5.branches(userId, companyId) : ['quick-entry', 'branches'],
    queryFn: ({ signal }) => authApi.phase5Branches(companyId, 1, signal),
    enabled: canRead,
    retry: false,
  });
  const branches = useMemo(() => {
    const paged = branchesQuery.data?.results ?? [];
    return paged.length > 0 ? paged : (currentCompany?.branches ?? []);
  }, [branchesQuery.data, currentCompany]);

  const accountsQuery = useQuery({
    queryKey: companyId && userId ? queryKeys.accountingAccounts(userId, companyId) : ['quick-entry', 'accounts'],
    queryFn: ({ signal }) => accountingAccounts(companyId, signal),
    enabled: canRead && moduleEnabled('accounting'),
    retry: false,
  });
  const activeAccounts = useMemo(() => (accountsQuery.data ?? []).filter((a) => a.is_active), [accountsQuery.data]);

  const categoriesQuery = useQuery({
    queryKey: companyId && userId ? queryKeys.accountingCategories(userId, companyId) : ['quick-entry', 'categories'],
    queryFn: ({ signal }) => accountingCategories(companyId, signal),
    enabled: canRead && moduleEnabled('accounting'),
    retry: false,
  });
  const allCategories = categoriesQuery.data ?? [];

  const investorsQuery = useQuery({
    queryKey: companyId && userId ? ['companies', userId, companyId, 'phase5', 'investors'] : ['quick-entry', 'investors'],
    queryFn: ({ signal }) => phase5Api.investors(companyId, 1, signal),
    enabled: canRead && moduleEnabled('investment'),
    retry: false,
  });
  const activeInvestors = useMemo(
    () => (investorsQuery.data?.results ?? []).filter((i) => i.is_active),
    [investorsQuery.data]
  );

  const stockVehiclesQuery = useQuery({
    queryKey: companyId && userId ? ['companies', userId, companyId, 'phase5', 'vehicles', 'quick-entry-stock'] : ['quick-entry', 'vehicles'],
    queryFn: ({ signal }) => phase5Api.vehicles(companyId, { page: 1, isSold: false }, signal),
    enabled: canRead && moduleEnabled('vehicle_management'),
    retry: false,
  });
  const stockVehicles = stockVehiclesQuery.data?.results ?? [];

  const investorVehiclesQuery = useQuery({
    queryKey: companyId && userId ? ['companies', userId, companyId, 'vehicle-management', 'register-summary', 1, '', 'stock', 'all'] : ['quick-entry', 'investor-vehicles'],
    queryFn: ({ signal }) => phase5Api.vehicleRegister(companyId, { page: 1, context: 'stock', status: 'all' }, signal),
    enabled: canRead && moduleEnabled('vehicle_management'),
    retry: false,
  });
  const investorVehicles = investorVehiclesQuery.data?.results ?? [];

  const allVehiclesQuery = useQuery({
    queryKey: companyId && userId ? ['companies', userId, companyId, 'phase5', 'vehicles', 'quick-entry-all'] : ['quick-entry', 'vehicles-all'],
    queryFn: ({ signal }) => phase5Api.vehicles(companyId, { page: 1 }, signal),
    enabled: canRead && moduleEnabled('vehicle_management'),
    retry: false,
  });
  const allVehicles = allVehiclesQuery.data?.results ?? [];

  const selectedVehiclePurchaseQuery = useQuery({
    queryKey: companyId && userId ? ['companies', userId, companyId, 'phase5', 'purchase-for-vehicle', form.vehicle_id] : ['quick-entry', 'purchase-for-vehicle', form.vehicle_id],
    queryFn: ({ signal }) => phase5Api.purchases(companyId, { page: 1, vehicleId: form.vehicle_id }, signal),
    enabled: canRead && ['pay_seller', 'vehicle_expense'].includes(actionId) && Boolean(form.vehicle_id),
    retry: false,
  });

  const salesQuery = useQuery({
    queryKey: companyId && userId ? ['companies', userId, companyId, 'phase5', 'sales', 'quick-entry'] : ['quick-entry', 'sales'],
    queryFn: ({ signal }) => phase5Api.sales(companyId, { page: 1 }, signal),
    enabled: canRead && moduleEnabled('vehicle_management'),
    retry: false,
  });
  const salesList = salesQuery.data?.results ?? [];

  const fundCreditsQuery = useQuery({
    queryKey: companyId && userId ? ['companies', userId, companyId, 'phase5', 'fund-credits', 'quick-entry'] : ['quick-entry', 'fund-credits'],
    queryFn: ({ signal }) => phase5Api.fundCredits(companyId, { page: 1 }, signal),
    enabled: canRead && pool === 'investor' && moduleEnabled('investment'),
    retry: false,
  });

  const jobsQuery = useQuery({
    queryKey: companyId && userId ? ['garage', userId, companyId, 'jobs', 'quick-entry'] : ['quick-entry', 'jobs'],
    queryFn: ({ signal }) => garageApi.jobs(companyId, 1, signal, { status: 'OPEN' }),
    enabled: canRead && pool === 'company' && moduleEnabled('garage'),
    retry: false,
  });
  const openJobs = jobsQuery.data?.results ?? [];
  const customerOpenJobs = openJobs.filter((j) => j.context === 'EXTERNAL_CUSTOMER');

  const labourPeopleQuery = useQuery({
    queryKey: companyId && userId ? ['garage', userId, companyId, 'labour-people', 'quick-entry'] : ['quick-entry', 'labour'],
    queryFn: ({ signal }) => garageApi.people(companyId, 1, signal),
    enabled: canRead && pool === 'company' && moduleEnabled('labour'),
    retry: false,
  });
  const activeStaff = useMemo(
    () => (labourPeopleQuery.data?.results ?? []).filter((p) => p.is_active),
    [labourPeopleQuery.data]
  );

  const accountingEventsQuery = useQuery({
    queryKey: companyId && userId ? ['accounting', userId, companyId, 'events', 'quick-entry'] : ['quick-entry', 'acct-events'],
    queryFn: ({ signal }) => accountingEvents(companyId, { page: 1 }, signal),
    enabled: canRead && pool === 'company' && moduleEnabled('accounting'),
    retry: false,
  });

  const productsQuery = useInventoryProducts(
    userId,
    { companyId, isActive: true, page: 1 },
    { enabled: canRead }
  );
  const activeProducts = productsQuery.data?.results ?? [];

  const createProductMutation = useCreateInventoryProduct(userId, companyId);
  const stockInMutation = useRecordStockIn(userId, companyId);

  const updateField = (key: string, value: string) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    setStatusBanner(null);
  };

  const selectAction = (next: EntryActionSpec) => {
    setPool(next.pool);
    setActionId(next.id);
    setStatusBanner(null);
    setInvAttachment(EMPTY_INVENTORY_ATTACHMENT);
    setExtraExpenseRows([]);
    setPartialCustomerVehicle(null);
    setForm({
      branch_id: form.branch_id || branches[0]?.id || '',
      account_id: form.account_id || activeAccounts[0]?.id || '',
      effective_at: localDateTime(),
      purchased_at: localDateTime(),
      sold_at: localDateTime(),
      unit: 'pcs',
      default_fitting_charge: '0.00',
      opening_stock: '0.00',
      price_type: 'PURCHASE',
      fitting_charge: '0.00',
    });
  };

  const filteredActions = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    if (!q) return ENTRY_ACTIONS.filter((a) => a.pool === pool);
    return ENTRY_ACTIONS.filter(
      (a) =>
        a.title.toLowerCase().includes(q) ||
        a.subtitle.toLowerCase().includes(q) ||
        a.keywords.some((k) => k.toLowerCase().includes(q))
    );
  }, [pool, searchText]);

  const invalidateAllQuickCaches = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId, 'phase5'] }),
      queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId, 'vehicle-management'] }),
      queryClient.invalidateQueries({ queryKey: queryKeys.accountingBase(userId, companyId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.inventory.base(userId, companyId) }),
      queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId] }),
      queryClient.invalidateQueries({ queryKey: ['accounting', userId, companyId] }),
      queryClient.invalidateQueries({ queryKey: ['quick-entry', companyId] }),
    ]);
  };

  const submitMutation = useMutation({
    mutationFn: async () => {
      if (!companyId || !userId) throw new Error('Select a Company before recording entries.');
      const branchId = form.branch_id || branches[0]?.id || '';
      const accountId = form.account_id || activeAccounts[0]?.id || '';

      switch (actionId) {
        case 'fund_credit': {
          return phase5Mutation(companyId, userId, 'investment', 'fund/credits/', {
            investor_id: form.investor_id,
            branch_id: branchId,
            account_id: accountId,
            amount: form.amount,
            reference: (form.reference ?? '').trim(),
            effective_at: toIso(form.effective_at),
          });
        }
        case 'return_principal': {
          return phase5Mutation(companyId, userId, 'investment', 'fund/principal-returns/', {
            investor_id: form.investor_id,
            branch_id: branchId,
            account_id: accountId,
            amount: form.amount,
            reference: (form.reference ?? '').trim(),
            effective_at: toIso(form.effective_at),
          });
        }
        case 'register_vehicle': {
          const costPaise = parseStrictPaise(form.purchase_cost || '0');
          const fundPaise = form.investor_id ? parseStrictPaise(form.investor_fund_amount || '0') : 0n;
          const runningPaise = parseStrictPaise(form.running_capital_amount || '0');
          if (costPaise === null || costPaise <= 0n) throw new Error('Enter a valid Purchase cost.');
          if (fundPaise === null || fundPaise < 0n || runningPaise === null || runningPaise < 0n) {
            throw new Error('Funding allocations cannot be negative.');
          }
          if (fundPaise + runningPaise > costPaise) {
            throw new Error('Investor Fund and Running Capital cannot exceed Purchase cost.');
          }
          const initPayPaise = parseStrictPaise(form.initial_payment_amount || '0');
          if (initPayPaise === null || initPayPaise < 0n) throw new Error('Enter a valid initial payment amount.');
          if (initPayPaise > fundPaise + runningPaise) {
            throw new Error('Allocate Investor Fund or Running Capital to cover the initial seller payment.');
          }
          return phase5Mutation(companyId, userId, 'vehicle-management', 'stock-vehicles/', {
            registration: (form.registration ?? '').trim().toUpperCase(),
            model: (form.model ?? '').trim(),
            branch_id: branchId,
            purchase_cost: formatPaiseDecimal(costPaise),
            seller_name: (form.seller_name ?? '').trim(),
            seller_phone: (form.seller_phone ?? '').trim(),
            investor_id: fundPaise > 0n ? form.investor_id : null,
            investor_fund_amount: formatPaiseDecimal(fundPaise),
            running_capital_amount: formatPaiseDecimal(runningPaise),
            purchased_at: form.purchased_at ? toIso(form.purchased_at) : undefined,
            allow_future_date: isFutureDateTime(form.purchased_at),
            initial_payment_amount: formatPaiseDecimal(initPayPaise),
            initial_payment_account_id: initPayPaise > 0n ? accountId : null,
          });
        }
        case 'vehicle_expense': {
          if (!form.vehicle_id) throw new Error('Select a Vehicle.');
          const assignedInvestorId = purchaseForSelectedVehicle?.investor_id ?? '';
          const isCompanyOnly = !assignedInvestorId && companyAccountant && form.funding_mode === 'COMPANY_ONLY';
          const invPayload = assignedInvestorId
            ? { investor_id: assignedInvestorId }
            : isCompanyOnly
              ? { investor_id: null, company_only: true }
              : { investor_id: form.investor_id || null };
          const effectiveAtIso = toIso(form.effective_at);
          const firstItem = invAttachment.productId
            ? {
                description: (form.description ?? '').trim(),
                ...(form.category_id ? { category_id: form.category_id } : {}),
                inventory_product_id: invAttachment.productId,
                inventory_quantity: invAttachment.quantity,
                inventory_price_type: invAttachment.priceType,
                fitting_charge: invAttachment.fittingCharge || '0.00',
                ...invPayload,
                effective_at: effectiveAtIso,
              }
            : {
                amount: form.amount,
                description: (form.description ?? '').trim(),
                ...(form.category_id ? { category_id: form.category_id } : {}),
                ...invPayload,
                effective_at: effectiveAtIso,
              };
          if (extraExpenseRows.length > 0) {
            const extraItems = extraExpenseRows.map((row, idx) => {
              const paise = parseStrictPaise(row.amount);
              if (paise === null || paise <= 0n) {
                throw new Error(`Enter a valid amount for expense #${idx + 2}.`);
              }
              return {
                amount: formatPaiseDecimal(paise),
                description: row.description.trim(),
                ...(row.category_id ? { category_id: row.category_id } : {}),
                ...invPayload,
                effective_at: effectiveAtIso,
              };
            });
            return phase5Mutation(companyId, userId, 'vehicle-management', `vehicles/${form.vehicle_id}/expenses/batch/`, {
              items: [firstItem, ...extraItems],
            });
          }
          return phase5Mutation(companyId, userId, 'vehicle-management', `vehicles/${form.vehicle_id}/expenses/`, firstItem);
        }
        case 'pay_seller': {
          const purchaseRow = selectedVehiclePurchaseQuery.data?.results?.[0];
          if (!purchaseRow) throw new Error('No Purchase record found for this Vehicle.');
          const allocFund = (form.investor_fund_amount ?? '').trim();
          const allocRun = (form.running_capital_amount ?? '').trim();
          const hasAlloc = Boolean(allocFund || allocRun);
          const allocFundPaise = allocFund ? parseStrictPaise(allocFund) : 0n;
          const allocRunPaise = allocRun ? parseStrictPaise(allocRun) : 0n;
          if (allocFundPaise === null || allocRunPaise === null || allocFundPaise < 0n || allocRunPaise < 0n) {
            throw new Error('Enter valid non-negative funding allocation amounts.');
          }
          return phase5Mutation(companyId, userId, 'vehicle-management', `purchases/${purchaseRow.id}/installments/`, {
            account_id: accountId,
            amount: form.amount,
            reference: (form.reference ?? '').trim(),
            effective_at: toIso(form.effective_at),
            ...(hasAlloc
              ? {
                  ...(form.investor_id ? { investor_id: form.investor_id } : {}),
                  investor_fund_amount: formatPaiseDecimal(allocFundPaise),
                  running_capital_amount: formatPaiseDecimal(allocRunPaise),
                }
              : {}),
          });
        }
        case 'confirm_sale': {
          const v = stockVehicles.find((row) => row.id === form.vehicle_id);
          if (!v) throw new Error('Select an unsold Stock Vehicle.');
          const initRecPaise = parseStrictPaise(form.initial_receipt_amount || '0');
          if (initRecPaise === null || initRecPaise < 0n) {
            throw new Error('Enter a valid initial receipt amount.');
          }
          return phase5Mutation(companyId, userId, 'vehicle-management', 'sales/', {
            vehicle_id: v.id,
            branch_id: v.branch_id,
            sale_price: form.sale_price,
            buyer_name: (form.buyer_name ?? '').trim(),
            buyer_phone: (form.buyer_phone ?? '').trim(),
            sold_at: form.sold_at ? toIso(form.sold_at) : undefined,
            ...(initRecPaise > 0n
              ? {
                  initial_receipt_amount: formatPaiseDecimal(initRecPaise),
                  initial_receipt_account_id: accountId,
                  initial_receipt_reference: (form.initial_receipt_reference ?? '').trim(),
                }
              : {}),
          });
        }
        case 'buyer_receipt': {
          if (!form.sale_id) throw new Error('Select a Sale record.');
          return phase5Mutation(companyId, userId, 'vehicle-management', `sales/${form.sale_id}/receipts/`, {
            account_id: accountId,
            amount: form.amount,
            reference: (form.reference ?? '').trim(),
            effective_at: toIso(form.effective_at),
          });
        }
        case 'customer_vehicle': {
          if (!moduleEnabled('garage')) {
            throw new Error('Garage module must be enabled to register Customer Vehicles.');
          }
          const registration = (form.registration ?? '').trim().toUpperCase();
          const model = (form.model ?? '').trim();
          const contactName = (form.contact_name ?? '').trim();
          const contactPhone = (form.contact_phone ?? '').trim();
          if (!registration || !model) {
            throw new Error('Registration number and model are required.');
          }
          if (!contactName || !contactPhone) {
            throw new Error('Customer name and phone are required.');
          }
          const createdVehicle =
            partialCustomerVehicle ??
            (await phase5Api.createVehicle(companyId, userId, {
              branch_id: branchId,
              registration,
              model,
            }));
          try {
            const job = await garageApi.createJob(companyId, userId, {
              vehicle_id: createdVehicle.id,
              branch_id: createdVehicle.branch_id,
              context: 'EXTERNAL_CUSTOMER',
              contact_name: contactName,
              contact_phone: contactPhone,
            });
            setPartialCustomerVehicle(null);
            return { ...createdVehicle, job_id: job.id };
          } catch (jobErr) {
            setPartialCustomerVehicle({
              id: createdVehicle.id,
              branch_id: createdVehicle.branch_id,
              registration: createdVehicle.registration,
            });
            await invalidateAllQuickCaches();
            const msg = jobErr instanceof Error ? jobErr.message : 'Customer job could not be created.';
            throw new Error(
              `Vehicle ${createdVehicle.registration} was registered, but opening it in Customer Vehicles failed: ${msg}`,
            );
          }
        }
        case 'garage_cost': {
          if (!form.job_id) throw new Error('Select an Open Garage Job.');
          if (invAttachment.productId) {
            return garageApi.customerCost(companyId, userId, form.job_id, {
              description: (form.description ?? '').trim(),
              ...(form.category_id ? { category_id: form.category_id } : {}),
              reference: (form.reference ?? '').trim(),
              inventory_product_id: invAttachment.productId,
              inventory_quantity: invAttachment.quantity,
              inventory_price_type: invAttachment.priceType,
              fitting_charge: invAttachment.fittingCharge || '0.00',
            });
          }
          return garageApi.customerCost(companyId, userId, form.job_id, {
            amount: form.amount,
            description: (form.description ?? '').trim(),
            ...(form.category_id ? { category_id: form.category_id } : {}),
            reference: (form.reference ?? '').trim(),
          });
        }
        case 'garage_charge': {
          if (!form.job_id) throw new Error('Select an Open Garage Job.');
          const targetJob = openJobs.find((j) => j.id === form.job_id);
          return garageApi.charge(companyId, userId, form.job_id, {
            amount: form.amount,
            expected_version: targetJob?.charge_version ?? 0,
            reason: (form.reason ?? '').trim() || 'Garage charge update',
            ...(form.reference?.trim() ? { reference: form.reference.trim() } : {}),
          });
        }
        case 'garage_receipt': {
          if (!form.job_id) throw new Error('Select an Open Garage Job.');
          return garageApi.receipt(companyId, userId, form.job_id, {
            account_id: accountId,
            amount: form.amount,
            reference: (form.reference ?? '').trim(),
            effective_at: toIso(form.effective_at),
          });
        }
        case 'labour_payment': {
          if (!form.person_id) throw new Error('Select a Staff / Mechanic.');
          return garageApi.payPerson(companyId, userId, form.person_id, {
            account_id: accountId,
            amount: form.amount,
            effective_at: toIso(form.effective_at),
            note: (form.note ?? '').trim(),
          });
        }
        case 'company_income': {
          if (!form.category_id) throw new Error('Select or add an Income category.');
          return accountingMutation(companyId, userId, 'incomes/', 'POST', {
            amount: form.amount,
            branch_id: form.branch_id || null,
            category_id: form.category_id,
            description: (form.description ?? '').trim(),
            source_reference: (form.reference ?? '').trim(),
            effective_at: toIso(form.effective_at),
          });
        }
        case 'company_expense': {
          if (!form.category_id) throw new Error('Select or add an Expense category.');
          return accountingMutation(companyId, userId, 'expenses/', 'POST', {
            amount: form.amount,
            branch_id: form.branch_id || null,
            category_id: form.category_id,
            description: (form.description ?? '').trim(),
            source_reference: (form.reference ?? '').trim(),
            effective_at: toIso(form.effective_at),
          });
        }
        case 'account_transfer': {
          if (!form.from_account_id || !form.to_account_id) throw new Error('Select both source and destination accounts.');
          return accountingMutation(companyId, userId, 'transfers/', 'POST', {
            branch_id: form.branch_id || null,
            from_account_id: form.from_account_id,
            to_account_id: form.to_account_id,
            amount: form.amount,
            effective_at: toIso(form.effective_at),
            reason: (form.reason ?? '').trim(),
            source_reference: (form.reference ?? '').trim(),
          });
        }
        case 'add_product': {
          return createProductMutation.mutateAsync({
            company_id: companyId,
            branch_id: branchId,
            name: (form.name ?? '').trim(),
            sku: (form.sku ?? '').trim(),
            ...(form.category_id ? { category_id: form.category_id } : {}),
            unit: (form.unit || 'pcs').trim(),
            purchase_price: form.purchase_price,
            retail_price: form.retail_price,
            default_fitting_charge: form.default_fitting_charge || '0.00',
            opening_stock: form.opening_stock || '0.00',
            reference: (form.reference ?? '').trim(),
            note: (form.note ?? '').trim(),
          });
        }
        case 'stock_in': {
          if (!form.product_id) throw new Error('Select an Inventory Product.');
          return stockInMutation.mutateAsync({
            productId: form.product_id,
            input: {
              company_id: companyId,
              quantity: form.quantity,
              ...(form.purchase_price?.trim() ? { purchase_price: form.purchase_price.trim() } : {}),
              ...(form.retail_price?.trim() ? { retail_price: form.retail_price.trim() } : {}),
              reference: (form.reference ?? '').trim(),
              note: (form.note ?? '').trim(),
            },
          });
        }
        default:
          throw new Error('Choose an entry action.');
      }
    },
    onSuccess: async (resultData) => {
      await invalidateAllQuickCaches();
      const spec = ENTRY_ACTIONS.find((a) => a.id === actionId);
      const msg = `${spec?.title ?? 'Entry'} saved to ledger.`;
      const resObj = resultData && typeof resultData === 'object' ? (resultData as Record<string, unknown>) : null;
      const createdId = typeof resObj?.id === 'string' ? resObj.id : typeof resObj?.vehicle_id === 'string' ? resObj.vehicle_id : '';
      let nextSteps: Array<{ label: string; targetActionId: EntryActionId; prefill?: Record<string, string> }> | undefined;
      if (actionId === 'register_vehicle' && createdId) {
        nextSteps = [
          { label: 'Next: Add Vehicle Expense', targetActionId: 'vehicle_expense', prefill: { vehicle_id: createdId } },
          { label: 'Next: Pay Seller', targetActionId: 'pay_seller', prefill: { vehicle_id: createdId } },
        ];
      } else if (actionId === 'customer_vehicle') {
        const createdJobId = typeof resObj?.job_id === 'string' ? resObj.job_id : '';
        nextSteps = [
          {
            label: 'Next: Add Garage Expense / Material',
            targetActionId: 'garage_cost',
            prefill: createdJobId ? { job_id: createdJobId } : undefined,
          },
        ];
      } else if (actionId === 'add_product' && createdId) {
        nextSteps = [{ label: 'Next: Stock In Product', targetActionId: 'stock_in', prefill: { product_id: createdId } }];
      } else if (actionId === 'garage_charge' && form.job_id) {
        nextSteps = [{ label: 'Next: Garage Receipt', targetActionId: 'garage_receipt', prefill: { job_id: form.job_id } }];
      }
      setStatusBanner({ tone: 'success', text: msg, nextSteps });
      onSuccess?.('Saved from Quick Entry', msg);
      if (defaultsStorageKey) {
        try {
          window.sessionStorage.setItem(
            defaultsStorageKey,
            JSON.stringify({ branch_id: form.branch_id || undefined, account_id: form.account_id || undefined }),
          );
        } catch {}
      }
      setInvAttachment(EMPTY_INVENTORY_ATTACHMENT);
      setExtraExpenseRows([]);
      setPartialCustomerVehicle(null);
      const keepVehicle = keepOpenAfterSave;
      setKeepOpenAfterSave(false);
      setForm((prev) => ({
        branch_id: prev.branch_id,
        account_id: prev.account_id,
        vehicle_id: keepVehicle ? prev.vehicle_id : '',
        investor_id: actionId === 'fund_credit' || keepVehicle ? prev.investor_id : '',
        effective_at: keepVehicle ? prev.effective_at : localDateTime(),
        purchased_at: localDateTime(),
        sold_at: localDateTime(),
        unit: 'pcs',
        default_fitting_charge: '0.00',
        opening_stock: '0.00',
      }));
    },
    onError: (err) => {
      setStatusBanner({ tone: 'error', text: extractError(err) });
    },
  });

  const activeSpec = ENTRY_ACTIONS.find((a) => a.id === actionId) ?? ENTRY_ACTIONS[0];
  const inputClass =
    'h-10 w-full rounded-xl border border-[#e2d8ce] bg-white/90 px-3 py-0 text-xs font-medium leading-normal text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white';
  const labelClass = 'flex min-w-0 flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300';

  const selectedVehicleBranch =
    allVehicles.find((v) => v.id === form.vehicle_id)?.branch_id || form.branch_id || branches[0]?.id || '';

  const selectedJobBranch =
    openJobs.find((j) => j.id === form.job_id)?.branch_id || form.branch_id || branches[0]?.id || '';

  const purchaseForSelectedVehicle = selectedVehiclePurchaseQuery.data?.results?.[0] ?? null;
  const assignedExpenseInvestorId =
    actionId === 'vehicle_expense' && purchaseForSelectedVehicle?.investor_id
      ? purchaseForSelectedVehicle.investor_id
      : '';
  const assignedExpenseInvestorName = useMemo(() => {
    if (!assignedExpenseInvestorId) return '';
    return activeInvestors.find((inv) => inv.id === assignedExpenseInvestorId)?.name || 'Assigned Investor';
  }, [assignedExpenseInvestorId, activeInvestors]);
  useEffect(() => {
    if (actionId !== 'vehicle_expense' || !assignedExpenseInvestorId) return;
    setForm((prev) => {
      if (prev.investor_id === assignedExpenseInvestorId && prev.funding_mode === 'FUND_FIRST') return prev;
      return { ...prev, investor_id: assignedExpenseInvestorId, funding_mode: 'FUND_FIRST' };
    });
  }, [actionId, assignedExpenseInvestorId]);
  const futurePurchaseDateWarning = actionId === 'register_vehicle' && isFutureDateTime(form.purchased_at);
  const openMobileAction = (id: EntryActionId) => {
    const spec = ENTRY_ACTIONS.find((item) => item.id === id);
    if (!spec) return;
    if (actionId !== id) selectAction(spec);
    setRecentActions((prev) => {
      const next = [id, ...prev.filter((item) => item !== id)].slice(0, 3);
      if (recentStorageKey) {
        try {
          window.sessionStorage.setItem(recentStorageKey, JSON.stringify(next));
        } catch {}
      }
      return next;
    });
    setMobileOptionalOpen(false);
    setMobileChoice(null);
    setMobileFormOpen(true);
  };
  const mobileTile = 'group flex h-full min-h-0 w-full flex-col items-center justify-center gap-1.5 rounded-3xl border-[1.5px] border-white/95 bg-white/55 px-2 py-2 text-center text-[11px] font-extrabold leading-tight tracking-tight text-gray-900 shadow-[inset_0_2px_2px_rgba(255,255,255,0.95),inset_0_-1px_2px_rgba(255,255,255,0.5),0_10px_26px_rgba(15,23,42,0.10)] backdrop-blur-2xl ring-1 ring-sky-200/35 transition-all hover:bg-white/75 active:scale-[0.97] sm:min-h-[120px] sm:gap-2.5 sm:p-4 sm:text-xs dark:border-white/25 dark:bg-zinc-800/55 dark:text-white dark:ring-white/10 dark:shadow-[inset_0_1.5px_1.5px_rgba(255,255,255,0.18),0_10px_26px_rgba(0,0,0,0.4)] cursor-pointer';

  const ownerOnly = Boolean(currentCompany?.company_wide_roles?.includes('owner') && !canPresentWriteActions);
  if (ownerOnly) {
    return (
      <div className="space-y-4 pb-10">
        <header className="flex items-center justify-between gap-2 border-b border-[#f2ebe5]/80 pb-3 dark:border-zinc-800">
          <h1 className="text-lg font-extrabold text-gray-950 dark:text-white sm:text-xl">Quick Entry</h1>
          <button
            type="button"
            onClick={() => onNavigateRoute('Dashboard')}
            className="min-h-10 rounded-full border border-white/85 bg-white/75 px-4 text-xs font-bold text-gray-800 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_10px_rgba(15,23,42,0.06)] backdrop-blur-xl transition hover:bg-white dark:border-white/15 dark:bg-zinc-800/80 dark:text-gray-100 cursor-pointer"
          >
            Back to dashboard
          </button>
        </header>
        <div className="grid max-w-2xl grid-cols-2 gap-3.5 sm:grid-cols-3">
          {moduleEnabled('labour') && (
            <button type="button" className={mobileTile} onClick={() => setOvertimeOpen(true)}>
              <span className="flex h-11 w-11 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl dark:border-white/15 dark:bg-white/10">
                <Clock className="h-5 w-5 text-[var(--theme-primary)]" />
              </span>
              <span>Add overtime</span>
            </button>
          )}
          {canRead && moduleEnabled('labour') && moduleEnabled('vehicle_management') && (
            <button type="button" className={mobileTile} onClick={() => setVehicleWorkOpen(true)}>
              <span className="flex h-11 w-11 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl dark:border-white/15 dark:bg-white/10">
                <Users className="h-5 w-5 text-[var(--theme-primary)]" />
              </span>
              <span>Vehicle workers</span>
            </button>
          )}
        </div>
        {vehicleWorkOpen && companyId && userId && <VehicleWorkModal companyId={companyId} userId={userId} canWrite={false} onClose={() => setVehicleWorkOpen(false)} />}
        {overtimeOpen && companyId && userId && <OvertimeModal companyId={companyId} userId={userId} canManageCredit={false} onClose={() => setOvertimeOpen(false)} />}
      </div>
    );
  }

  return (
    <div className={`${mobileMore ? 'space-y-3 pb-10' : 'space-y-3 pb-10 max-sm:flex max-sm:h-[calc(100dvh-134px-env(safe-area-inset-top)-env(safe-area-inset-bottom))] max-sm:flex-col max-sm:space-y-2 max-sm:overflow-hidden max-sm:pb-1'}`}>
      {/* Header */}
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#f2ebe5]/80 pb-2 dark:border-zinc-800 sm:pb-3">
        <div className="min-w-0">
          <h1 className="text-lg font-extrabold tracking-tight text-gray-950 dark:text-white sm:text-xl">
            Quick Entry Hub
          </h1>
        </div>

        {/* Search across all entry types (Ctrl+K / /) */}
        <label className="relative hidden min-w-[240px] sm:block sm:w-80">
          <Search className="pointer-events-none absolute left-3.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
          <input
            ref={searchInputRef}
            type="text"
            value={searchText}
            onChange={(e) => {
              setSearchText(e.target.value);
              if (e.target.value.trim()) setMobileMore(true);
            }}
            placeholder="Search actions… (e.g. vandi, expense, fund)"
            className="h-10 w-full rounded-full border border-white/85 bg-white/75 pl-9 pr-14 text-xs font-medium text-gray-900 shadow-[inset_0_1px_1.5px_rgba(255,255,255,0.95),0_4px_14px_rgba(15,23,42,0.06)] backdrop-blur-2xl outline-none focus:border-[var(--theme-primary)] dark:border-white/15 dark:bg-zinc-900/80 dark:text-white"
          />
          <kbd className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md border border-[#e2d8ce] bg-white/80 px-1.5 py-0.5 font-sans text-[10px] font-bold text-gray-500 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-400">
            Ctrl K
          </kbd>
        </label>
      </header>

      {/* Recent Actions Strip (Desktop) */}
      {recentActions.length > 0 && !searchText.trim() && (
        <div className="hidden flex-wrap items-center gap-1.5 sm:flex">
          <span className="text-[10px] font-bold uppercase tracking-wider text-gray-400">Recent:</span>
          {recentActions.map((id) => {
            const spec = ENTRY_ACTIONS.find((item) => item.id === id);
            if (!spec) return null;
            return (
              <button
                key={id}
                type="button"
                onClick={() => openMobileAction(id)}
                className="inline-flex h-7 items-center gap-1 rounded-full border border-white/85 bg-white/70 px-3 text-[11px] font-bold text-gray-700 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9)] backdrop-blur-xl transition hover:bg-white hover:text-[var(--theme-primary)] dark:border-white/15 dark:bg-zinc-800/70 dark:text-gray-200 cursor-pointer"
              >
                <span>{spec.title.split('·')[0].trim()}</span>
              </button>
            );
          })}
        </div>
      )}

      <section className={`${mobileMore ? 'shrink-0 space-y-3' : 'flex min-h-0 flex-1 flex-col sm:block'}`} aria-label="Quick actions">
        <div className={`mx-auto grid w-full max-w-sm grid-cols-2 gap-2.5 sm:max-w-none sm:grid-cols-4 sm:gap-3.5 ${mobileMore ? '' : 'min-h-0 flex-1 grid-rows-4 pb-1 sm:grid-rows-none sm:pb-0'}`}>
          {canPresentWriteActions && moduleEnabled('vehicle_management') && <button type="button" className={mobileTile} onClick={() => setMobileChoice('vehicle')}><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl sm:h-12 sm:w-12 dark:border-white/15 dark:bg-white/10"><Car className="h-5 w-5 text-[var(--theme-primary)] sm:h-6 sm:w-6" /></span><span>Add vehicle</span></button>}
          {canPresentWriteActions && <button type="button" className={mobileTile} onClick={() => setMobileChoice('expense')}><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl sm:h-12 sm:w-12 dark:border-white/15 dark:bg-white/10"><Receipt className="h-5 w-5 text-[var(--theme-primary)] sm:h-6 sm:w-6" /></span><span>Add expense</span></button>}
          {canRead && moduleEnabled('labour') && moduleEnabled('vehicle_management') && <button type="button" className={mobileTile} onClick={() => setVehicleWorkOpen(true)}><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl sm:h-12 sm:w-12 dark:border-white/15 dark:bg-white/10"><Users className="h-5 w-5 text-[var(--theme-primary)] sm:h-6 sm:w-6" /></span><span>Vehicle workers</span></button>}
          {(currentCompany?.roles?.some(role => role === 'owner' || role === 'accountant') || companyAccountant) && moduleEnabled('labour') && <button type="button" className={mobileTile} onClick={() => setOvertimeOpen(true)}><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl sm:h-12 sm:w-12 dark:border-white/15 dark:bg-white/10"><Clock className="h-5 w-5 text-[var(--theme-primary)] sm:h-6 sm:w-6" /></span><span>Add overtime</span></button>}
          {canPresentWriteActions && moduleEnabled('labour') && <button type="button" className={mobileTile} onClick={() => setAttendanceOpen(true)}><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl sm:h-12 sm:w-12 dark:border-white/15 dark:bg-white/10"><CalendarCheck2 className="h-5 w-5 text-[var(--theme-primary)] sm:h-6 sm:w-6" /></span><span>Manual attendance</span></button>}
          {canPresentWriteActions && moduleEnabled('garage') && <button type="button" className={mobileTile} onClick={() => openMobileAction('garage_job')}><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl sm:h-12 sm:w-12 dark:border-white/15 dark:bg-white/10"><Wrench className="h-5 w-5 text-[var(--theme-primary)] sm:h-6 sm:w-6" /></span><span>Garage job</span></button>}
          {canPresentWriteActions && moduleEnabled('garage') && <button type="button" className={mobileTile} onClick={() => openMobileAction('garage_receipt')}><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl sm:h-12 sm:w-12 dark:border-white/15 dark:bg-white/10"><CheckCircle2 className="h-5 w-5 text-[var(--theme-primary)] sm:h-6 sm:w-6" /></span><span>Customer receipt</span></button>}
          {canRead && <button type="button" className={`${mobileTile} hidden sm:flex`} onClick={() => setMobileChoice('view')}><span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl dark:border-white/15 dark:bg-white/10"><Search className="h-6 w-6 text-[var(--theme-primary)]" /></span><span>View expenses</span></button>}
          <button type="button" className={`${mobileTile} sm:hidden`} aria-expanded={mobileMore} onClick={() => { setMobileMore(value => !value); setMobileChoice(null); }}><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-white/90 bg-white/70 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_4px_12px_rgba(14,165,233,0.14)] backdrop-blur-xl dark:border-white/15 dark:bg-white/10"><Package className="h-5 w-5 text-[var(--theme-primary)]" /></span><span>{mobileMore ? 'Hide more' : 'More'}</span></button>
        </div>

        {/* Desktop collapsible toggle for all 18 entries & recent ledger */}
        <div className="hidden items-center justify-between pt-1 sm:flex">
          <button
            type="button"
            aria-expanded={mobileMore}
            onClick={() => setMobileMore((value) => !value)}
            className="inline-flex h-9 items-center gap-1.5 rounded-full border border-white/85 bg-white/70 px-4 text-xs font-bold text-gray-800 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_10px_rgba(15,23,42,0.06)] backdrop-blur-xl transition hover:bg-white dark:border-white/15 dark:bg-zinc-800/75 dark:text-gray-100 cursor-pointer"
          >
            <Package className="h-3.5 w-3.5 text-[var(--theme-primary)]" />
            <span>{mobileMore ? 'Hide all entries & recent ledger' : 'All entries & recent ledger (18)'}</span>
          </button>
        </div>
        {mobileChoice && (
          <div
            className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/35 p-4 backdrop-blur-md"
            onClick={() => setMobileChoice(null)}
            onKeyDown={(event) => {
              if (event.key === 'Escape') setMobileChoice(null);
            }}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-label={mobileChoice === 'vehicle' ? 'Choose vehicle type' : mobileChoice === 'expense' ? 'Choose expense type' : 'Choose where to look'}
              className="w-full max-w-lg space-y-3.5 rounded-3xl border border-white/85 bg-white/85 p-4 shadow-[inset_0_1px_1.5px_rgba(255,255,255,0.95),0_24px_60px_rgba(15,23,42,0.22)] backdrop-blur-2xl dark:border-white/15 dark:bg-zinc-900/88"
              onClick={(event) => event.stopPropagation()}
            >
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">
                  {mobileChoice === 'vehicle' ? 'Choose vehicle type' : mobileChoice === 'expense' ? 'Choose expense type' : 'Choose where to look'}
                </h2>
                <button
                  type="button"
                  aria-label="Close"
                  onClick={() => setMobileChoice(null)}
                  className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-white/80 bg-white/75 text-gray-700 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.08)] backdrop-blur-xl transition active:scale-95 dark:border-white/15 dark:bg-zinc-800/80 dark:text-gray-200 cursor-pointer"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <button
                  type="button"
                  className={mobileTile}
                  onClick={() => {
                    const choice = mobileChoice;
                    setMobileChoice(null);
                    if (choice === 'view') onNavigateRoute('Garage Jobs');
                    else openMobileAction(choice === 'vehicle' ? 'customer_vehicle' : 'garage_cost');
                  }}
                >
                  <Wrench className="h-5 w-5 text-[var(--theme-primary)]" />
                  <span>Customer</span>
                </button>
                <button
                  type="button"
                  className={mobileTile}
                  onClick={() => {
                    const choice = mobileChoice;
                    setMobileChoice(null);
                    if (choice === 'view') onNavigateRoute('Stock / Investor');
                    else openMobileAction(choice === 'vehicle' ? 'register_vehicle' : 'vehicle_expense');
                  }}
                >
                  <Car className="h-5 w-5 text-[var(--theme-primary)]" />
                  <span>Investor / Stock</span>
                </button>
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Pool Switcher Tabs */}
      <div className={`${mobileMore ? 'flex' : 'hidden'} flex-wrap items-center gap-2`}>
        {(
          [
            { id: 'investor', label: 'Investor & Vehicle Pool', icon: Car },
            { id: 'company', label: 'Company & Garage Pool', icon: Building2 },
            { id: 'inventory', label: 'Shared Inventory', icon: Package },
          ] as const
        ).map((tab) => {
          const Icon = tab.icon;
          const active = pool === tab.id && !searchText.trim();
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => {
                setPool(tab.id);
                setSearchText('');
                const firstForPool = ENTRY_ACTIONS.find((a) => a.pool === tab.id);
                if (firstForPool) selectAction(firstForPool);
              }}
              className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-2 text-xs font-extrabold transition cursor-pointer ${
                active
                  ? 'bg-[#18181b] text-white shadow-xs dark:bg-white dark:text-black'
                  : 'border border-[#e2d8ce] bg-white text-gray-700 hover:bg-[#fcfaf8] dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* Action Selector Cards */}
      <div className={`${mobileMore ? 'grid' : 'hidden'} grid-cols-2 gap-2 lg:grid-cols-4`}>
        {currentCompany?.roles?.some(role => role === 'owner' || role === 'accountant') && moduleEnabled('labour') && !searchText.trim() && pool === 'investor' && (
          <button type="button" onClick={() => setOvertimeOpen(true)} className="hidden min-h-11 flex-col items-start justify-center gap-1 rounded-xl border border-[#e5ddd4] bg-white p-2.5 text-left transition hover:border-gray-400 dark:border-zinc-800 dark:bg-zinc-900 sm:flex sm:p-3">
            <Clock className="h-4 w-4 text-[var(--theme-primary)]" />
            <span className="text-xs font-extrabold text-gray-950 dark:text-white">Add overtime</span>
            <span className="text-[11px] text-gray-500 dark:text-gray-400">Record extra hours</span>
          </button>
        )}
        {canRead && moduleEnabled('labour') && moduleEnabled('vehicle_management') && !searchText.trim() && pool === 'investor' && (
          <button type="button" onClick={() => setVehicleWorkOpen(true)} className="hidden min-h-11 flex-col items-start justify-center gap-1 rounded-xl border border-[#e5ddd4] bg-white p-2.5 text-left transition hover:border-gray-400 dark:border-zinc-800 dark:bg-zinc-900 sm:flex sm:p-3">
            <Users className="h-4 w-4 text-[var(--theme-primary)]" />
            <span className="text-xs font-extrabold text-gray-950 dark:text-white">Vehicle workers</span>
            <span className="text-[11px] text-gray-500 dark:text-gray-400">Add workers or view work</span>
          </button>
        )}
        {filteredActions.map((item) => {
          const selected = actionId === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => openMobileAction(item.id)}
              className={`flex min-w-0 flex-col justify-between rounded-xl border p-2.5 text-left transition cursor-pointer max-sm:backdrop-blur-xl sm:p-3 ${
                selected
                  ? 'border-[var(--theme-primary)] bg-[var(--theme-primary-soft)] shadow-xs ring-1 ring-[var(--theme-primary)]'
                  : 'border-[#e5ddd4] bg-white hover:border-gray-400 max-sm:bg-white/80 max-sm:shadow-[inset_0_1px_1px_rgba(255,255,255,0.7),0_2px_8px_rgba(15,23,42,0.06)] dark:border-zinc-800 dark:bg-zinc-900 dark:max-sm:bg-zinc-900/90'
              }`}
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded-full border border-[#e2d8ce] bg-[#fcfaf8] px-2 py-0.5 text-[9px] font-extrabold uppercase tracking-wider text-gray-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300">
                    {item.badge}
                  </span>
                  {selected && <Sparkles className="h-3.5 w-3.5 text-[var(--theme-primary)]" />}
                </div>
                <div className="mt-1.5 text-xs font-extrabold text-gray-950 dark:text-white">{item.title}</div>
                <div className="mt-0.5 line-clamp-2 text-[11px] text-gray-500 dark:text-gray-400">{item.subtitle}</div>
              </div>
            </button>
          );
        })}
      </div>

      {vehicleWorkOpen && companyId && userId && (
        <VehicleWorkModal companyId={companyId} userId={userId} canWrite={canPresentWriteActions} onClose={() => setVehicleWorkOpen(false)} />
      )}
      {overtimeOpen && companyId && userId && (
        <OvertimeModal companyId={companyId} userId={userId} canManageCredit={Boolean(currentCompany?.roles?.includes('accountant'))} onClose={() => setOvertimeOpen(false)} />
      )}
      {attendanceOpen && companyId && userId && (
        <ManualAttendanceModal companyId={companyId} userId={userId} onClose={() => setAttendanceOpen(false)} />
      )}

      {/* Active Entry Form (centered liquid-glass modal on mobile & desktop) */}
      {mobileFormOpen && typeof document !== 'undefined' && createPortal(
      <div
        ref={mobileDialog}
        role="dialog"
        aria-modal="true"
        aria-label={activeSpec.title}
        className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-md"
        onClick={() => { if (!submitMutation.isPending && !jobBusy) setMobileFormOpen(false); }}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && !submitMutation.isPending && !jobBusy) { event.preventDefault(); setMobileFormOpen(false); }
          if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && actionId !== 'garage_job' && !submitMutation.isPending) {
            event.preventDefault();
            setKeepOpenAfterSave(false);
            submitMutation.mutate();
          }
          if (event.key !== 'Tab') return;
          const items = Array.from(mobileDialog.current?.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [href], [tabindex]:not([tabindex="-1"])') ?? []);
          if (!items.length) return;
          if (event.shiftKey && document.activeElement === items[0]) { event.preventDefault(); items[items.length - 1].focus(); }
          else if (!event.shiftKey && document.activeElement === items[items.length - 1]) { event.preventDefault(); items[0].focus(); }
        }}
      >
      <div className="max-h-[90dvh] w-full max-w-xl overflow-y-auto rounded-3xl" onClick={(event) => event.stopPropagation()}>
      {actionId === 'garage_job' ? (
        <div className="rounded-2xl border border-[#e2d8ce] bg-white p-4 shadow-xs max-sm:rounded-3xl max-sm:border-white/85 max-sm:bg-white/85 max-sm:shadow-[inset_0_1px_1.5px_rgba(255,255,255,0.95),0_24px_60px_rgba(15,23,42,0.22)] max-sm:backdrop-blur-2xl dark:border-zinc-800 dark:bg-zinc-900 dark:max-sm:border-white/15 dark:max-sm:bg-zinc-900/88">
          <GarageNewJob
            companyId={companyId}
            userId={userId}
            onClose={() => mobile ? setMobileFormOpen(false) : selectAction(ENTRY_ACTIONS.find((a) => a.id === 'garage_cost')!)}
            onBusyChange={setJobBusy}
            onCreated={async (created) => {
              await invalidateAllQuickCaches();
              setStatusBanner({
                tone: 'success',
                text: `Garage Job created for ${created.vehicle_registration}. You can add costs below or open Garage Jobs.`,
              });
              onSuccess?.('Garage Job Created', `${created.vehicle_registration} opened.`);
            }}
          />
        </div>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!submitMutation.isPending) submitMutation.mutate();
          }}
          className="space-y-3 rounded-3xl border border-white/85 bg-white/90 p-4 shadow-[inset_0_1px_1.5px_rgba(255,255,255,0.95),0_24px_60px_rgba(15,23,42,0.22)] backdrop-blur-2xl dark:border-white/15 dark:bg-zinc-900/92 sm:p-5"
        >
          <div className="flex items-start justify-between gap-2 border-b border-[#f0e7df] pb-2.5 dark:border-zinc-800">
            <div className="min-w-0">
              <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">{activeSpec.title}</h2>
              <p className="text-[11px] text-gray-500 dark:text-gray-400">{activeSpec.subtitle}</p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <span className="hidden rounded-full bg-[#fcfaf8] px-2.5 py-1 text-[10px] font-bold text-gray-500 border border-[#e2d8ce] dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300 sm:inline-block">
                {activeSpec.badge}
              </span>
              <button
                ref={mobileClose}
                type="button"
                aria-label="Close"
                disabled={submitMutation.isPending || jobBusy}
                onClick={() => setMobileFormOpen(false)}
                className="flex h-10 w-10 items-center justify-center rounded-full border border-white/85 bg-white/75 text-gray-700 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.08)] backdrop-blur-xl transition active:scale-95 disabled:opacity-50 dark:border-white/15 dark:bg-zinc-800/80 dark:text-gray-200 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {statusBanner && (
            <div
              role={statusBanner.tone === 'error' ? 'alert' : 'status'}
              className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs font-semibold ${
                statusBanner.tone === 'error'
                  ? 'border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300'
                  : 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300'
              }`}
            >
              <span className="flex items-center gap-1.5">
                {statusBanner.tone === 'success' && <CheckCircle2 className="h-4 w-4 shrink-0" />}
                <span>{statusBanner.text}</span>
              </span>
              {statusBanner.nextSteps && statusBanner.nextSteps.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  {statusBanner.nextSteps.map((step) => (
                    <button
                      key={step.targetActionId}
                      type="button"
                      onClick={() => {
                        const targetSpec = ENTRY_ACTIONS.find((a) => a.id === step.targetActionId);
                        if (!targetSpec) return;
                        selectAction(targetSpec);
                        if (step.prefill) {
                          setForm((prev) => ({ ...prev, ...step.prefill }));
                        }
                      }}
                      className="h-7 rounded-lg bg-[#18181b] px-2.5 text-[10px] font-bold text-white hover:bg-black dark:bg-white dark:text-black cursor-pointer"
                    >
                      {step.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {futurePurchaseDateWarning && (
            <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
              Purchase date is set in the future ({formatDate(form.purchased_at)}). Click <strong>Confirm & Save</strong> to save anyway.
            </div>
          )}

          {/* Step 1: Select Vehicle first for Vehicle Expense */}
          {actionId === 'vehicle_expense' && (
            <div className="space-y-1.5">
              <span className="block text-[11px] font-bold text-gray-600 dark:text-gray-300">Vehicle *</span>
              <GlassSelect
                ariaLabel="Vehicle"
                placeholder="Select investor vehicle..."
                value={form.vehicle_id ?? ''}
                placement="inline"
                searchable
                searchPlaceholder="Search investor vehicle number or model..."
                options={investorVehicles.map((v) => ({
                  value: v.id,
                  label: `${v.registration} · ${v.model}`,
                  sublabel: `${v.branch_name}${v.is_sold ? ' · SOLD' : ''}`,
                }))}
                onChange={(nextId) => {
                  setForm((prev) => ({ ...prev, vehicle_id: nextId, investor_id: '', funding_mode: 'FUND_FIRST' }));
                  setStatusBanner(null);
                }}
              />
            </div>
          )}

          {/* Inventory Attachment for Vehicle Expense (after vehicle chosen) or Garage Job Cost */}
          {((actionId === 'vehicle_expense' && Boolean(form.vehicle_id)) || actionId === 'garage_cost') && companyId && userId && (
            <InventoryAttachmentSection
              companyId={companyId}
              userId={userId}
              branchId={actionId === 'vehicle_expense' ? selectedVehicleBranch : selectedJobBranch}
              value={invAttachment}
              onChange={setInvAttachment}
              disabled={submitMutation.isPending}
              idPrefix={`quick-${actionId}-inv`}
            />
          )}

          <div className={actionId === 'vehicle_expense' && !form.vehicle_id ? 'hidden' : 'grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3'}>
            {/* Common Branch Field where needed */}
            {['fund_credit', 'return_principal', 'register_vehicle', 'customer_vehicle', 'company_income', 'company_expense', 'account_transfer', 'add_product'].includes(actionId) && (
              <div className={labelClass}>
                <span>Branch {['company_income', 'company_expense', 'account_transfer'].includes(actionId) ? '(optional)' : '*'}</span>
                <GlassSelect
                  ariaLabel="Branch"
                  placeholder={['company_income', 'company_expense', 'account_transfer'].includes(actionId) ? 'Company-wide' : 'Select branch...'}
                  value={form.branch_id ?? (['company_income', 'company_expense', 'account_transfer'].includes(actionId) ? '' : branches[0]?.id ?? '')}
                  placement="inline"
                  options={branches.map((b) => ({ value: b.id, label: b.name }))}
                  onChange={(nextId) => updateField('branch_id', nextId)}
                />
              </div>
            )}

            {actionId === 'vehicle_expense' && companyAccountant && !assignedExpenseInvestorId && (
              <div className={labelClass}>
                <span>Funding Source</span>
                <GlassSelect
                  ariaLabel="Funding Source"
                  placeholder="Investor Fund first (Default)"
                  value={form.funding_mode ?? 'FUND_FIRST'}
                  placement="inline"
                  options={[
                    { value: 'FUND_FIRST', label: 'Investor Fund first (Default)' },
                    { value: 'COMPANY_ONLY', label: 'Company Running Capital only' },
                  ]}
                  onChange={(mode) => {
                    const nextMode = mode || 'FUND_FIRST';
                    setForm((prev) => ({
                      ...prev,
                      funding_mode: nextMode,
                      ...(nextMode === 'COMPANY_ONLY' ? { investor_id: '' } : {}),
                    }));
                  }}
                />
              </div>
            )}

            {/* Locked Assigned Investor Pill for Vehicle Expense */}
            {actionId === 'vehicle_expense' && assignedExpenseInvestorId && (
              <div className={labelClass}>
                <span>Investor (Assigned &amp; Locked)</span>
                <div
                  role="status"
                  aria-label={`Assigned investor ${assignedExpenseInvestorName} locked`}
                  className="flex h-10 items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50/80 px-3 text-xs font-bold text-emerald-900 dark:border-emerald-800/60 dark:bg-emerald-950/50 dark:text-emerald-200"
                >
                  <span className="truncate">{assignedExpenseInvestorName}</span>
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-white/80 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-200">
                    <Lock className="h-3 w-3" />
                    Locked
                  </span>
                </div>
              </div>
            )}

            {/* Investor Field */}
            {(['fund_credit', 'return_principal', 'register_vehicle'].includes(actionId) ||
              (actionId === 'vehicle_expense' && form.funding_mode !== 'COMPANY_ONLY' && !assignedExpenseInvestorId)) &&
              moduleEnabled('investment') && (
                <div className={labelClass}>
                  <span>Investor {actionId === 'fund_credit' || actionId === 'return_principal' ? '*' : '(optional)'}</span>
                  <GlassSelect
                    ariaLabel="Investor"
                    placeholder={actionId === 'fund_credit' || actionId === 'return_principal' ? 'Select investor...' : 'None / Decide later'}
                    value={form.investor_id ?? ''}
                    placement="inline"
                    searchable={activeInvestors.length > 4}
                    searchPlaceholder="Search investor..."
                    options={activeInvestors.map((inv) => ({ value: inv.id, label: inv.name }))}
                    onChange={(nextId) => updateField('investor_id', nextId)}
                  />
                </div>
              )}

            {/* Vehicle Select (vehicle_expense uses Step 1 GlassSelect above) */}
            {['pay_seller', 'confirm_sale'].includes(actionId) && (
              <div className={labelClass}>
                <span>Vehicle *</span>
                <GlassSelect
                  ariaLabel="Vehicle"
                  placeholder="Select vehicle..."
                  value={form.vehicle_id ?? ''}
                  placement="inline"
                  searchable
                  searchPlaceholder="Search vehicle number or model..."
                  options={(actionId === 'confirm_sale' ? stockVehicles : investorVehicles).map((v) => ({
                    value: v.id,
                    label: `${v.registration} · ${v.model}`,
                    sublabel: `${v.branch_name}${v.is_sold ? ' · SOLD' : ''}`,
                  }))}
                  onChange={(nextId) => {
                  setForm((prev) => ({ ...prev, vehicle_id: nextId, investor_id: '', funding_mode: 'FUND_FIRST' }));
                  setStatusBanner(null);
                }}
                />
                {actionId === 'pay_seller' && form.vehicle_id && purchaseForSelectedVehicle && (
                  <span className="text-[10px] font-semibold text-sky-700 dark:text-sky-300">
                    Seller: {purchaseForSelectedVehicle.seller_name} · Payable {formatMoney(purchaseForSelectedVehicle.seller_payable)}
                    {(() => {
                      const unfunded = Number(purchaseForSelectedVehicle.purchase_cost) - Number(purchaseForSelectedVehicle.investor_fund_amount) - Number(purchaseForSelectedVehicle.running_capital_amount);
                      return unfunded > 0.001 ? ` · Unfunded Due ${formatMoney(unfunded.toFixed(2))}` : '';
                    })()}
                  </span>
                )}
              </div>
            )}

            {/* Sale Select */}
            {actionId === 'buyer_receipt' && (
              <div className={labelClass}>
                <span>Vehicle Sale *</span>
                <GlassSelect
                  ariaLabel="Vehicle Sale"
                  placeholder="Select sale..."
                  value={form.sale_id ?? ''}
                  placement="inline"
                  searchable={salesList.length > 4}
                  searchPlaceholder="Search sale..."
                  options={salesList.map((s) => ({
                    value: s.id,
                    label: `${s.vehicle_registration} · ${s.buyer_name} · Due ${formatMoney(s.receivable)}`,
                  }))}
                  onChange={(nextId) => updateField('sale_id', nextId)}
                />
              </div>
            )}

            {/* Garage Job Select */}
            {['garage_cost', 'garage_charge', 'garage_receipt'].includes(actionId) && (
              <div className={labelClass}>
                <span>Open Garage Job *</span>
                <GlassSelect
                  ariaLabel="Open Garage Job"
                  placeholder="Select customer vehicle..."
                  value={form.job_id ?? ''}
                  placement="inline"
                  searchable={customerOpenJobs.length > 4}
                  searchPlaceholder="Search customer vehicle..."
                  options={customerOpenJobs.map((j) => ({
                    value: j.id,
                    label: `${j.vehicle_registration} · ${j.vehicle_model} (${j.contact_name || 'Customer'})`,
                  }))}
                  onChange={(nextId) => updateField('job_id', nextId)}
                />
              </div>
            )}

            {/* Labour Staff Select + Inline Quick Add Staff */}
            {actionId === 'labour_payment' && (
              <div className="flex min-w-0 flex-col gap-1">
                <div className="flex items-center justify-between gap-2 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                  <span>Staff / Mechanic *</span>
                  <button
                    type="button"
                    onClick={() => {
                      setInlineStaffError(null);
                      setInlineStaffOpen((prev) => !prev);
                    }}
                    className="text-[10px] font-bold text-[var(--theme-primary)] hover:underline cursor-pointer"
                  >
                    {inlineStaffOpen ? 'Close staff form' : '+ Add Staff'}
                  </button>
                </div>
                <GlassSelect
                  ariaLabel="Staff / Mechanic"
                  placeholder="Select mechanic / staff..."
                  value={form.person_id ?? ''}
                  placement="inline"
                  searchable={activeStaff.length > 4}
                  searchPlaceholder="Search staff..."
                  options={activeStaff.map((p) => ({
                    value: p.id,
                    label: `${p.name} (${p.branch_name})`,
                  }))}
                  onChange={(nextId) => updateField('person_id', nextId)}
                />
                {inlineStaffOpen && (
                  <div className="mt-1 space-y-1.5 rounded-lg border border-[#e2d8ce] bg-[#faf8f6] p-2 dark:border-zinc-700 dark:bg-zinc-900">
                    <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                      <input
                        type="text"
                        aria-label="New staff name"
                        placeholder="Full name *"
                        value={inlineStaffName}
                        onChange={(e) => setInlineStaffName(e.target.value)}
                        className={inputClass}
                      />
                      <input
                        type="text"
                        aria-label="New staff phone"
                        placeholder="Phone (optional)"
                        value={inlineStaffPhone}
                        onChange={(e) => setInlineStaffPhone(e.target.value)}
                        className={inputClass}
                      />
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={inlineStaffBusy || !inlineStaffName.trim() || !(form.branch_id || branches[0]?.id)}
                        onClick={async () => {
                          setInlineStaffBusy(true);
                          setInlineStaffError(null);
                          try {
                            const created = await garageApi.createPerson(companyId, userId, {
                              branch_id: form.branch_id || branches[0]?.id,
                              name: inlineStaffName.trim(),
                              phone: inlineStaffPhone.trim(),
                            });
                            await queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId, 'labour-people'] });
                            updateField('person_id', created.id);
                            setInlineStaffName('');
                            setInlineStaffPhone('');
                            setInlineStaffOpen(false);
                          } catch (err) {
                            setInlineStaffError(extractError(err));
                          } finally {
                            setInlineStaffBusy(false);
                          }
                        }}
                        className="h-8 rounded-lg bg-[#18181b] px-3 text-[11px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                      >
                        {inlineStaffBusy ? 'Adding…' : 'Create & Select'}
                      </button>
                      {inlineStaffError && <span role="alert" className="text-[10px] text-red-600">{inlineStaffError}</span>}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Inventory Product Select */}
            {actionId === 'stock_in' && (
              <div className={labelClass}>
                <span>Inventory Product *</span>
                <GlassSelect
                  ariaLabel="Inventory Product"
                  placeholder="Select product..."
                  value={form.product_id ?? ''}
                  placement="inline"
                  searchable={activeProducts.length > 4}
                  searchPlaceholder="Search product..."
                  options={activeProducts.map((p) => ({
                    value: p.id,
                    label: `${p.name} (${p.stock_qty} ${p.unit} in stock)`,
                  }))}
                  onChange={(nextId) => updateField('product_id', nextId)}
                />
              </div>
            )}

            {/* Register Vehicle + Purchase / Customer Vehicle fields */}
            {['register_vehicle', 'customer_vehicle'].includes(actionId) && (
              <>
                <label className={labelClass}>
                  <span>Registration No. *</span>
                  <input
                    required
                    maxLength={40}
                    value={form.registration ?? ''}
                    onChange={(e) => updateField('registration', e.target.value.toUpperCase())}
                    placeholder="e.g. KL11C5626"
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Model / Description *</span>
                  <input
                    required
                    maxLength={160}
                    value={form.model ?? ''}
                    onChange={(e) => updateField('model', e.target.value)}
                    placeholder="e.g. 2018 Swift VXI"
                    className={inputClass}
                  />
                </label>
              </>
            )}

            {actionId === 'customer_vehicle' && (
              <>
                <label className={labelClass}>
                  <span>Customer Name *</span>
                  <input
                    required
                    maxLength={160}
                    value={form.contact_name ?? ''}
                    onChange={(e) => updateField('contact_name', e.target.value)}
                    placeholder="e.g. Rajesh"
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Customer Phone *</span>
                  <input
                    required
                    maxLength={40}
                    value={form.contact_phone ?? ''}
                    onChange={(e) => updateField('contact_phone', e.target.value)}
                    placeholder="e.g. 9876543210"
                    className={inputClass}
                  />
                </label>
              </>
            )}

            {actionId === 'register_vehicle' && (
              <>
                <label className={labelClass}>
                  <span>Purchase Cost (₹) *</span>
                  <input
                    required
                    type="number"
                    min="0.01"
                    step="0.01"
                    value={form.purchase_cost ?? ''}
                    onChange={(e) => updateField('purchase_cost', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Seller Name *</span>
                  <input
                    required
                    maxLength={160}
                    value={form.seller_name ?? ''}
                    onChange={(e) => updateField('seller_name', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Seller Phone</span>
                  <input
                    maxLength={40}
                    value={form.seller_phone ?? ''}
                    onChange={(e) => updateField('seller_phone', e.target.value)}
                    className={inputClass}
                  />
                </label>
                {form.investor_id && companyAccountant && (
                  <label className={labelClass}>
                    <span>Investor Fund Allocation (₹)</span>
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      value={form.investor_fund_amount ?? ''}
                      onChange={(e) => updateField('investor_fund_amount', e.target.value)}
                      placeholder="0.00"
                      className={inputClass}
                    />
                  </label>
                )}
                {companyAccountant && (
                  <label className={labelClass}>
                    <span>Running Capital Allocation (₹)</span>
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      value={form.running_capital_amount ?? ''}
                      onChange={(e) => updateField('running_capital_amount', e.target.value)}
                      placeholder="0.00"
                      className={inputClass}
                    />
                  </label>
                )}
                <label className={labelClass}>
                  <span>Initial Seller Payment (0 allowed)</span>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={form.initial_payment_amount ?? ''}
                    onChange={(e) => updateField('initial_payment_amount', e.target.value)}
                    placeholder="0.00"
                    className={inputClass}
                  />
                </label>
              </>
            )}
            {actionId === 'pay_seller' && companyAccountant && purchaseForSelectedVehicle && (() => {
              const alreadyFunded = Number(purchaseForSelectedVehicle.investor_fund_amount) + Number(purchaseForSelectedVehicle.running_capital_amount);
              const unfunded = Math.max(0, Number(purchaseForSelectedVehicle.purchase_cost) - alreadyFunded);
              if (unfunded <= 0) return null;
              const netPaidAfter = Number(purchaseForSelectedVehicle.seller_paid) + Number(form.amount || '0');
              const needed = Math.max(0, netPaidAfter - alreadyFunded);
              const suggestedAmt = (needed > 0 ? needed : unfunded).toFixed(2);
              return (
                <>
                  {moduleEnabled('investment') && !purchaseForSelectedVehicle.investor_id && (
                    <div className={labelClass}>
                      <span>Investor (if allocating Investor Fund)</span>
                      <GlassSelect
                        ariaLabel="Investor (if allocating Investor Fund)"
                        placeholder="None"
                        value={form.investor_id ?? ''}
                        placement="inline"
                        searchable={activeInvestors.length > 4}
                        searchPlaceholder="Search investor..."
                        options={[
                          { value: '', label: 'None' },
                          ...activeInvestors.map((inv) => ({ value: inv.id, label: inv.name })),
                        ]}
                        onChange={(nextId) => updateField('investor_id', nextId)}
                      />
                    </div>
                  )}
                  {moduleEnabled('investment') && (
                    <label className={labelClass}>
                      <span>Allocate Investor Fund Now (₹)</span>
                      <input
                        type="number"
                        min="0"
                        step="0.01"
                        value={form.investor_fund_amount ?? ''}
                        onChange={(e) => updateField('investor_fund_amount', e.target.value)}
                        placeholder="0.00"
                        className={inputClass}
                      />
                    </label>
                  )}
                  <label className={labelClass}>
                    <span>Allocate Running Capital Now (₹)</span>
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      value={form.running_capital_amount ?? ''}
                      onChange={(e) => updateField('running_capital_amount', e.target.value)}
                      placeholder="0.00"
                      className={inputClass}
                    />
                  </label>
                  <div className="sm:col-span-2 lg:col-span-3 flex flex-wrap items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
                    <span>
                      Suggestion (not auto-applied): {purchaseForSelectedVehicle.investor_id ? `Investor Fund ${formatMoney(suggestedAmt)}` : `Running Capital ${formatMoney(suggestedAmt)}`}
                    </span>
                    {purchaseForSelectedVehicle.investor_id && moduleEnabled('investment') && (
                      <button
                        type="button"
                        onClick={() => setForm((prev) => ({ ...prev, investor_fund_amount: suggestedAmt, running_capital_amount: '0.00' }))}
                        className="rounded border border-amber-300 bg-white px-2 py-0.5 text-[10px] font-bold text-amber-900 hover:bg-amber-100 dark:border-amber-700 dark:bg-zinc-900 dark:text-amber-200"
                      >
                        Use Investor suggestion
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setForm((prev) => ({ ...prev, investor_fund_amount: '0.00', running_capital_amount: suggestedAmt }))}
                      className="rounded border border-amber-300 bg-white px-2 py-0.5 text-[10px] font-bold text-amber-900 hover:bg-amber-100 dark:border-amber-700 dark:bg-zinc-900 dark:text-amber-200"
                    >
                      Use Running Capital suggestion
                    </button>
                  </div>
                </>
              );
            })()}

            {/* Confirm Sale Fields */}
            {actionId === 'confirm_sale' && (
              <>
                <label className={labelClass}>
                  <span>Sale Price (₹) *</span>
                  <input
                    required
                    type="number"
                    min="0.01"
                    step="0.01"
                    value={form.sale_price ?? ''}
                    onChange={(e) => updateField('sale_price', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Buyer Name *</span>
                  <input
                    required
                    maxLength={160}
                    value={form.buyer_name ?? ''}
                    onChange={(e) => updateField('buyer_name', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Buyer Phone *</span>
                  <input
                    required
                    maxLength={40}
                    value={form.buyer_phone ?? ''}
                    onChange={(e) => updateField('buyer_phone', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Initial Receipt at Sale (0 allowed)</span>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={form.initial_receipt_amount ?? ''}
                    onChange={(e) => updateField('initial_receipt_amount', e.target.value)}
                    placeholder="0.00"
                    className={inputClass}
                  />
                </label>
                {Number(form.initial_receipt_amount || '0') > 0 && (
                  <label className={labelClass}>
                    <span>Receipt Reference *</span>
                    <input
                      required
                      maxLength={200}
                      value={form.initial_receipt_reference ?? ''}
                      onChange={(e) => updateField('initial_receipt_reference', e.target.value)}
                      className={inputClass}
                    />
                  </label>
                )}
              </>
            )}

            {/* Add Product Fields */}
            {actionId === 'add_product' && (
              <>
                <label className={labelClass}>
                  <span>Product Name *</span>
                  <input
                    required
                    maxLength={160}
                    value={form.name ?? ''}
                    onChange={(e) => updateField('name', e.target.value)}
                    placeholder="e.g. Brake Pad Set"
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>SKU (auto if blank)</span>
                  <input
                    maxLength={64}
                    value={form.sku ?? ''}
                    onChange={(e) => updateField('sku', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <div className={labelClass}>
                  <span>Unit</span>
                  <GlassSelect
                    ariaLabel="Unit"
                    placeholder="Select unit..."
                    value={form.unit ?? 'pcs'}
                    placement="inline"
                    options={INVENTORY_UNITS.map((u) => ({ value: u, label: u }))}
                    onChange={(nextVal) => updateField('unit', nextVal)}
                  />
                </div>
                <label className={labelClass}>
                  <span>Purchase Price (₹) *</span>
                  <input
                    required
                    type="number"
                    min="0"
                    step="0.01"
                    value={form.purchase_price ?? ''}
                    onChange={(e) => updateField('purchase_price', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Retail Price (₹) *</span>
                  <input
                    required
                    type="number"
                    min="0"
                    step="0.01"
                    value={form.retail_price ?? ''}
                    onChange={(e) => updateField('retail_price', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Opening Stock</span>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={form.opening_stock ?? '0.00'}
                    onChange={(e) => updateField('opening_stock', e.target.value)}
                    className={inputClass}
                  />
                </label>
              </>
            )}

            {/* Stock In Fields */}
            {actionId === 'stock_in' && (
              <>
                <label className={labelClass}>
                  <span>Quantity to Add *</span>
                  <input
                    required
                    type="number"
                    min="0.01"
                    step="0.01"
                    value={form.quantity ?? ''}
                    onChange={(e) => updateField('quantity', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Updated Purchase Price (optional)</span>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={form.purchase_price ?? ''}
                    onChange={(e) => updateField('purchase_price', e.target.value)}
                    className={inputClass}
                  />
                </label>
                <label className={labelClass}>
                  <span>Updated Retail Price (optional)</span>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={form.retail_price ?? ''}
                    onChange={(e) => updateField('retail_price', e.target.value)}
                    className={inputClass}
                  />
                </label>
              </>
            )}

            {/* Smart Searchable DB Categories */}
            {['vehicle_expense', 'garage_cost', 'company_income', 'company_expense', 'add_product'].includes(actionId) && (
              <SmartCategorySelect
                companyId={companyId}
                userId={userId}
                kind={
                  actionId === 'vehicle_expense'
                    ? 'VEHICLE_EXPENSE'
                    : actionId === 'garage_cost'
                      ? 'GARAGE_COST'
                      : actionId === 'company_income'
                        ? 'INCOME'
                        : actionId === 'company_expense'
                          ? 'EXPENSE'
                          : 'INVENTORY_PRODUCT'
                }
                label={
                  ['company_income', 'company_expense'].includes(actionId)
                    ? 'Category *'
                    : 'Category (Search or press Enter to add)'
                }
                required={['company_income', 'company_expense'].includes(actionId)}
                allowClear={!['company_income', 'company_expense'].includes(actionId)}
                categories={allCategories}
                canManage={companyAccountant && moduleEnabled('accounting')}
                value={form.category_id ?? ''}
                onChange={(catId, catLabel) => {
                  setForm((prev) => ({
                    ...prev,
                    category_id: catId,
                    ...(catLabel && !prev.description ? { description: catLabel } : {}),
                  }));
                }}
              />
            )}

            {/* Amount Field for direct monetary actions */}
            {(['fund_credit', 'return_principal', 'pay_seller', 'buyer_receipt', 'garage_charge', 'garage_receipt', 'labour_payment', 'company_income', 'company_expense', 'account_transfer'].includes(actionId) ||
              (['vehicle_expense', 'garage_cost'].includes(actionId) && !invAttachment.productId)) && (
              <label className={labelClass}>
                <span>{actionId === 'garage_charge' ? 'Customer Charge (₹) *' : 'Amount (₹) *'}</span>
                <input
                  required
                  type="number"
                  min="0.01"
                  step="0.01"
                  value={form.amount ?? ''}
                  onChange={(e) => updateField('amount', e.target.value)}
                  className={inputClass}
                />
              </label>
            )}

            {/* Cash / Bank Account Field + Inline Add Account */}
            {(['fund_credit', 'return_principal', 'pay_seller', 'buyer_receipt', 'garage_receipt', 'labour_payment'].includes(actionId) ||
              (actionId === 'register_vehicle' && Number(form.initial_payment_amount || '0') > 0) ||
              (actionId === 'confirm_sale' && Number(form.initial_receipt_amount || '0') > 0)) && (
              <div className="flex min-w-0 flex-col gap-1">
                <div className="flex items-center justify-between gap-2 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                  <span>Cash / Bank Account *</span>
                  {companyAccountant && moduleEnabled('accounting') && (
                    <button
                      type="button"
                      onClick={() => {
                        setInlineAccountError(null);
                        setInlineAccountOpen((prev) => !prev);
                      }}
                      className="text-[10px] font-bold text-[var(--theme-primary)] hover:underline cursor-pointer"
                    >
                      {inlineAccountOpen ? 'Close account form' : '+ Add Account'}
                    </button>
                  )}
                </div>
                <GlassSelect
                  ariaLabel="Cash / Bank Account"
                  placeholder="Select account..."
                  value={form.account_id ?? activeAccounts[0]?.id ?? ''}
                  placement="inline"
                  searchable={activeAccounts.length > 4}
                  searchPlaceholder="Search account..."
                  options={activeAccounts.map((acc) => ({
                    value: acc.id,
                    label: `${acc.label} (${acc.account_type})`,
                  }))}
                  onChange={(nextId) => updateField('account_id', nextId)}
                />
                {inlineAccountOpen && companyAccountant && (
                  <div className="mt-1 space-y-1.5 rounded-lg border border-[#e2d8ce] bg-[#faf8f6] p-2 dark:border-zinc-700 dark:bg-zinc-900">
                    <div className="grid grid-cols-[110px_minmax(0,1fr)_auto] gap-1.5">
                      <GlassSelect
                        ariaLabel="Quick account type"
                        placeholder="Type"
                        compact
                        placement="inline"
                        value={inlineAccountType}
                        options={[
                          { value: 'CASH', label: 'Cash' },
                          { value: 'BANK', label: 'Bank' },
                        ]}
                        onChange={(nextType) => setInlineAccountType(nextType as 'CASH' | 'BANK')}
                      />
                      <input
                        type="text"
                        aria-label="Quick account name"
                        placeholder="Account name *"
                        value={inlineAccountLabel}
                        onChange={(e) => setInlineAccountLabel(e.target.value)}
                        className={inputClass}
                      />
                      <button
                        type="button"
                        disabled={inlineAccountBusy || !inlineAccountLabel.trim()}
                        onClick={async () => {
                          setInlineAccountBusy(true);
                          setInlineAccountError(null);
                          try {
                            const created = await accountingMutation<{ id: string }>(companyId, userId, 'accounts/', 'POST', {
                              account_type: inlineAccountType,
                              label: inlineAccountLabel.trim(),
                            });
                            await queryClient.invalidateQueries({ queryKey: queryKeys.accountingBase(userId, companyId) });
                            if (created?.id) updateField('account_id', created.id);
                            setInlineAccountLabel('');
                            setInlineAccountOpen(false);
                          } catch (err) {
                            setInlineAccountError(extractError(err));
                          } finally {
                            setInlineAccountBusy(false);
                          }
                        }}
                        className="h-9 rounded-lg bg-[#18181b] px-2.5 text-[11px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                      >
                        {inlineAccountBusy ? 'Adding…' : 'Create'}
                      </button>
                    </div>
                    {inlineAccountError && <span role="alert" className="block text-[10px] text-red-600">{inlineAccountError}</span>}
                  </div>
                )}
              </div>
            )}

            {/* Transfer From / To Accounts */}
            {actionId === 'account_transfer' && (
              <>
                <div className={labelClass}>
                  <span>From Account *</span>
                  <GlassSelect
                    ariaLabel="From Account"
                    placeholder="Select source..."
                    value={form.from_account_id ?? ''}
                    placement="inline"
                    searchable={activeAccounts.length > 4}
                    searchPlaceholder="Search source account..."
                    options={activeAccounts.map((acc) => ({
                      value: acc.id,
                      label: `${acc.label} (${acc.account_type})`,
                    }))}
                    onChange={(nextId) => updateField('from_account_id', nextId)}
                  />
                </div>
                <div className={labelClass}>
                  <span>To Account *</span>
                  <GlassSelect
                    ariaLabel="To Account"
                    placeholder="Select destination..."
                    value={form.to_account_id ?? ''}
                    placement="inline"
                    searchable={activeAccounts.length > 4}
                    searchPlaceholder="Search destination account..."
                    options={activeAccounts
                      .filter((a) => a.id !== form.from_account_id)
                      .map((acc) => ({
                        value: acc.id,
                        label: `${acc.label} (${acc.account_type})`,
                      }))}
                    onChange={(nextId) => updateField('to_account_id', nextId)}
                  />
                </div>
              </>
            )}

            {/* Description / Reason / Note / Reference */}
            {['vehicle_expense', 'garage_cost', 'company_income', 'company_expense'].includes(actionId) && (
              <label className={labelClass}>
                <span>Description {['company_income', 'company_expense'].includes(actionId) ? '*' : '(optional)'}</span>
                <input
                  required={['company_income', 'company_expense'].includes(actionId)}
                  maxLength={500}
                  value={form.description ?? ''}
                  onChange={(e) => updateField('description', e.target.value)}
                  placeholder="Optional note or detail..."
                  className={inputClass}
                />
              </label>
            )}

            {(actionId === 'account_transfer' || actionId === 'garage_charge') && (
              <label className={labelClass}>
                <span>Reason {actionId === 'garage_charge' ? '*' : '*'}</span>
                <input
                  required
                  maxLength={300}
                  value={form.reason ?? ''}
                  onChange={(e) => updateField('reason', e.target.value)}
                  placeholder={actionId === 'garage_charge' ? 'Service / repair billing reason' : undefined}
                  className={inputClass}
                />
              </label>
            )}

            {['labour_payment', 'add_product', 'stock_in'].includes(actionId) && (
              <div className="sm:hidden col-span-full">
                <button
                  type="button"
                  aria-expanded={mobileOptionalOpen}
                  onClick={() => setMobileOptionalOpen((open) => !open)}
                  className="min-h-10 rounded-lg border border-[#e5ddd4] bg-gray-50 px-3 text-xs font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200"
                >
                  {mobileOptionalOpen ? 'Hide more options' : 'More options (optional)'}
                </button>
              </div>
            )}

            {['labour_payment', 'add_product', 'stock_in'].includes(actionId) && (
              <label className={`${labelClass} ${mobileOptionalOpen ? '' : 'max-sm:hidden'}`}>
                <span>Note (optional)</span>
                <input
                  maxLength={300}
                  value={form.note ?? ''}
                  onChange={(e) => updateField('note', e.target.value)}
                  className={inputClass}
                />
              </label>
            )}

            {['fund_credit', 'return_principal', 'pay_seller', 'buyer_receipt', 'garage_charge', 'garage_cost', 'garage_receipt', 'company_income', 'company_expense', 'account_transfer', 'add_product', 'stock_in'].includes(actionId) && (() => {
              const refRequired = ['fund_credit', 'return_principal', 'buyer_receipt', 'garage_cost', 'garage_receipt', 'company_income', 'company_expense', 'account_transfer'].includes(actionId);
              const showToggleOnlyForOptional = !refRequired && !['labour_payment', 'add_product', 'stock_in'].includes(actionId);
              return (
                <>
                  {showToggleOnlyForOptional && (
                    <div className="sm:hidden col-span-full">
                      <button
                        type="button"
                        aria-expanded={mobileOptionalOpen}
                        onClick={() => setMobileOptionalOpen((open) => !open)}
                        className="min-h-10 rounded-lg border border-[#e5ddd4] bg-gray-50 px-3 text-xs font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200"
                      >
                        {mobileOptionalOpen ? 'Hide more options' : 'More options (optional)'}
                      </button>
                    </div>
                  )}
                  <label className={`${labelClass} ${!refRequired && !mobileOptionalOpen ? 'max-sm:hidden' : ''}`}>
                    <span>
                      Reference / Voucher{' '}
                      {refRequired ? '*' : '(optional)'}
                    </span>
                    <input
                      required={refRequired}
                      maxLength={200}
                      value={form.reference ?? ''}
                      onChange={(e) => updateField('reference', e.target.value)}
                      placeholder="Voucher / receipt / ref no."
                      className={inputClass}
                    />
                  </label>
                </>
              );
            })()}

            {/* Date Picker */}
            {actionId === 'register_vehicle' && (
              <label className={labelClass}>
                <span>Purchase Date *</span>
                <input
                  required
                  type="datetime-local"
                  value={form.purchased_at ?? localDateTime()}
                  onClick={(e) => { try { e.currentTarget.showPicker?.(); } catch {} }}
                  onChange={(e) => updateField('purchased_at', e.target.value)}
                  className={inputClass}
                />
              </label>
            )}
            {actionId === 'confirm_sale' && (
              <label className={labelClass}>
                <span>Sold Date *</span>
                <input
                  required
                  type="datetime-local"
                  value={form.sold_at ?? localDateTime()}
                  onClick={(e) => { try { e.currentTarget.showPicker?.(); } catch {} }}
                  onChange={(e) => updateField('sold_at', e.target.value)}
                  className={inputClass}
                />
              </label>
            )}
            {['fund_credit', 'return_principal', 'vehicle_expense', 'pay_seller', 'buyer_receipt', 'garage_receipt', 'labour_payment', 'company_income', 'company_expense', 'account_transfer'].includes(actionId) && (
              <label className={labelClass}>
                <span>Date & Time *</span>
                <input
                  required
                  type="datetime-local"
                  value={form.effective_at ?? localDateTime()}
                  onClick={(e) => { try { e.currentTarget.showPicker?.(); } catch {} }}
                  onChange={(e) => updateField('effective_at', e.target.value)}
                  className={inputClass}
                />
              </label>
            )}
          </div>

          {/* Mobile-friendly Multi-Expense Batch Rows for Vehicle Expense */}
          {actionId === 'vehicle_expense' && form.vehicle_id && (
            <div className="mt-3 space-y-2">
              {extraExpenseRows.map((row, idx) => (
                <div
                  key={row.id}
                  className="rounded-2xl border border-[#e2d8ce] bg-white/75 p-3 backdrop-blur-md dark:border-zinc-800 dark:bg-zinc-900/60"
                >
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <span className="text-[11px] font-bold text-gray-700 dark:text-gray-200">
                      Expense #{idx + 2}
                    </span>
                    <button
                      type="button"
                      aria-label={`Remove expense #${idx + 2}`}
                      onClick={() => setExtraExpenseRows((prev) => prev.filter((item) => item.id !== row.id))}
                      className="inline-flex h-7 w-7 items-center justify-center rounded-full border border-[#e2d8ce] text-gray-500 transition hover:border-red-300 hover:text-red-600 dark:border-zinc-700 dark:text-gray-400 cursor-pointer"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                    <SmartCategorySelect
                      companyId={companyId}
                      userId={userId}
                      kind="VEHICLE_EXPENSE"
                      label="Category"
                      allowClear
                      categories={allCategories}
                      canManage={companyAccountant && moduleEnabled('accounting')}
                      value={row.category_id}
                      onChange={(catId, catLabel) => {
                        setExtraExpenseRows((prev) =>
                          prev.map((item) =>
                            item.id === row.id
                              ? {
                                  ...item,
                                  category_id: catId,
                                  ...(catLabel && !item.description ? { description: catLabel } : {}),
                                }
                              : item
                          )
                        );
                      }}
                    />
                    <label className={labelClass}>
                      <span>Amount (₹) *</span>
                      <input
                        required
                        type="number"
                        min="0.01"
                        step="0.01"
                        value={row.amount}
                        onChange={(e) =>
                          setExtraExpenseRows((prev) =>
                            prev.map((item) => (item.id === row.id ? { ...item, amount: e.target.value } : item))
                          )
                        }
                        placeholder="0.00"
                        className={inputClass}
                      />
                    </label>
                    <label className={labelClass}>
                      <span>Description (optional)</span>
                      <input
                        maxLength={500}
                        value={row.description}
                        onChange={(e) =>
                          setExtraExpenseRows((prev) =>
                            prev.map((item) => (item.id === row.id ? { ...item, description: e.target.value } : item))
                          )
                        }
                        placeholder="Optional note..."
                        className={inputClass}
                      />
                    </label>
                  </div>
                </div>
              ))}

              <div className="flex flex-wrap items-center justify-between gap-2">
                <button
                  type="button"
                  disabled={extraExpenseRows.length >= 49}
                  onClick={() =>
                    setExtraExpenseRows((prev) => [
                      ...prev,
                      { id: `exp-${Date.now()}-${prev.length}`, category_id: '', amount: '', description: '' },
                    ])
                  }
                  className="inline-flex min-h-10 items-center gap-1.5 rounded-full border border-dashed border-[#c9bfb4] bg-white/70 px-3.5 text-xs font-bold text-gray-800 transition hover:border-[var(--theme-primary)] hover:text-[var(--theme-primary)] disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900/60 dark:text-gray-200 cursor-pointer"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>Add another expense</span>
                </button>
                {extraExpenseRows.length > 0 && (() => {
                  const row1Paise = !invAttachment.productId ? (parseStrictPaise(form.amount ?? '') ?? 0n) : 0n;
                  const extraPaise = extraExpenseRows.reduce((sum, r) => sum + (parseStrictPaise(r.amount) ?? 0n), 0n);
                  const totalCount = extraExpenseRows.length + 1;
                  return (
                    <span className="rounded-full bg-[#faf8f5] px-3 py-1 text-[11px] font-bold tabular-nums text-gray-700 dark:bg-zinc-800 dark:text-gray-200">
                      {totalCount} expenses · {formatMoney(formatPaiseDecimal(row1Paise + extraPaise))}
                      {invAttachment.productId ? ' + part' : ''}
                    </span>
                  );
                })()}
              </div>
            </div>
          )}

          <div className={`${actionId === 'vehicle_expense' && !form.vehicle_id ? 'hidden' : 'flex'} flex-wrap items-center justify-end gap-2 border-t border-[#efe7df] pt-3 mt-3 dark:border-zinc-800`}>
            <button
              type="button"
              disabled={submitMutation.isPending}
              onClick={() => {
                setKeepOpenAfterSave(true);
                submitMutation.mutate();
              }}
              className="inline-flex h-10 items-center justify-center gap-1.5 rounded-full border border-[#e2d8ce] bg-white/80 px-4 text-xs font-bold text-gray-800 transition hover:bg-white disabled:opacity-50 max-sm:min-h-11 max-sm:flex-1 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-100 cursor-pointer"
            >
              <span>Save &amp; Add Another</span>
            </button>
            <button
              type="submit"
              disabled={submitMutation.isPending}
              onClick={() => setKeepOpenAfterSave(false)}
              className="inline-flex h-10 items-center justify-center gap-2 rounded-full bg-[#18181b] px-5 text-xs font-extrabold text-white transition hover:bg-black disabled:opacity-50 max-sm:min-h-11 max-sm:flex-1 dark:bg-white dark:text-black cursor-pointer"
            >
              {submitMutation.isPending ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Zap className="h-3.5 w-3.5" />}
              <span>
                {submitMutation.isPending
                  ? 'Saving Entry...'
                  : futurePurchaseDateWarning
                    ? 'Confirm & Save Entry'
                    : 'Save Entry'}
              </span>
            </button>
          </div>
        </form>
      )}
      </div>
      </div>,
      document.body)}

      {/* Live Ledger / Recent Entries Preview (Excel-style bottom view + 1-click Edit in Workspace) */}
      <div className={`${mobileMore ? '' : 'hidden'} rounded-2xl border border-[#e5ddd4] bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900`}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-extrabold uppercase tracking-wider text-gray-800 dark:text-gray-200">
              {pool === 'investor'
                ? 'Live Investor & Vehicle Records'
                : pool === 'company'
                  ? 'Recent Company Accounting & Open Garage Jobs'
                  : 'Shared Inventory Stock'}
            </h3>
            <p className="text-[11px] text-gray-500 dark:text-gray-400">
              Click any item to open its full edit, correction, or payment controls in its main workspace.
            </p>
          </div>
          <button
            type="button"
            onClick={() =>
              onNavigateRoute(
                pool === 'investor' ? 'Stock / Investor' : pool === 'company' ? 'Garage Jobs' : 'Inventory'
              )
            }
            className="inline-flex items-center gap-1 rounded-full border border-[#e2d8ce] px-3 py-1.5 text-[11px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
          >
            <span>Open Full Page</span>
            <ArrowRight className="h-3 w-3" />
          </button>
        </div>

        {pool === 'investor' && (
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <div>
              <div className="mb-1.5 text-[11px] font-extrabold text-gray-600 dark:text-gray-300">Recent Vehicles</div>
              <div className="divide-y divide-[#f0e7df] rounded-xl border border-[#efe7df] dark:divide-zinc-800 dark:border-zinc-800">
                {allVehicles.slice(0, 6).map((v) => (
                  <div key={v.id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                    <div className="min-w-0">
                      <div className="truncate font-bold text-gray-950 dark:text-white">
                        {v.registration} · {v.model}
                      </div>
                      <div className="text-[10px] text-gray-500">
                        {v.branch_name} · {v.is_sold ? 'Sold' : 'In Stock'}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => onNavigateRoute(v.is_sold ? 'Sold Vehicles' : 'Stock / Investor', v.id)}
                      className="shrink-0 rounded-lg border border-[#e2d8ce] px-2.5 py-1 text-[10px] font-bold hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer"
                    >
                      Open / Edit
                    </button>
                  </div>
                ))}
                {allVehicles.length === 0 && (
                  <div className="p-3 text-center text-xs text-gray-400">No vehicles recorded yet.</div>
                )}
              </div>
            </div>
            <div>
              <div className="mb-1.5 text-[11px] font-extrabold text-gray-600 dark:text-gray-300">Recent Investor Fund Credits</div>
              <div className="divide-y divide-[#f0e7df] rounded-xl border border-[#efe7df] dark:divide-zinc-800 dark:border-zinc-800">
                {(fundCreditsQuery.data?.results ?? []).slice(0, 6).map((fc) => {
                  const invName = activeInvestors.find((i) => i.id === fc.investor_id)?.name ?? 'Investor';
                  return (
                  <div key={fc.id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                    <div className="min-w-0">
                      <div className="truncate font-bold text-gray-950 dark:text-white">
                        {invName} · {formatMoney(fc.amount)}
                      </div>
                      <div className="text-[10px] text-gray-500">
                        Ref: {fc.reference || '—'} · {formatDate(fc.effective_at)}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => onNavigateRoute('Investor Fund')}
                      className="shrink-0 rounded-lg border border-[#e2d8ce] px-2.5 py-1 text-[10px] font-bold hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer"
                    >
                      Open Fund
                    </button>
                  </div>
                  );
                })}
                {(fundCreditsQuery.data?.results ?? []).length === 0 && (
                  <div className="p-3 text-center text-xs text-gray-400">No investor fund credits yet.</div>
                )}
              </div>
            </div>
          </div>
        )}

        {pool === 'company' && (
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <div>
              <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-extrabold text-gray-600 dark:text-gray-300">
                <Wrench className="h-3.5 w-3.5" />
                <span>Open Garage Jobs</span>
              </div>
              <div className="divide-y divide-[#f0e7df] rounded-xl border border-[#efe7df] dark:divide-zinc-800 dark:border-zinc-800">
                {openJobs.slice(0, 6).map((j) => (
                  <div key={j.id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                    <div className="min-w-0">
                      <div className="truncate font-bold text-gray-950 dark:text-white">
                        {j.vehicle_registration} · {j.vehicle_model}
                      </div>
                      <div className="text-[10px] text-gray-500">
                        {j.context === 'STOCK' ? 'Stock Vehicle' : j.contact_name || 'Customer'} · Due {formatMoney(j.outstanding)}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => onNavigateRoute('Garage Jobs')}
                      className="shrink-0 rounded-lg border border-[#e2d8ce] px-2.5 py-1 text-[10px] font-bold hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer"
                    >
                      Open Job
                    </button>
                  </div>
                ))}
                {openJobs.length === 0 && (
                  <div className="p-3 text-center text-xs text-gray-400">No open garage jobs right now.</div>
                )}
              </div>
            </div>
            <div>
              <div className="mb-1.5 text-[11px] font-extrabold text-gray-600 dark:text-gray-300">Recent Accounting Entries</div>
              <div className="divide-y divide-[#f0e7df] rounded-xl border border-[#efe7df] dark:divide-zinc-800 dark:border-zinc-800">
                {(accountingEventsQuery.data?.results ?? []).slice(0, 6).map((ev) => (
                  <div key={ev.id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                    <div className="min-w-0">
                      <div className="truncate font-bold text-gray-950 dark:text-white">
                        {ev.description || ev.event_type} · {formatMoney(ev.amount)}
                      </div>
                      <div className="text-[10px] text-gray-500">
                        {ev.event_type}{ev.category_name ? ` · ${ev.category_name}` : ''} · {formatDate(ev.effective_at)}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => onNavigateRoute('Transactions')}
                      className="shrink-0 rounded-lg border border-[#e2d8ce] px-2.5 py-1 text-[10px] font-bold hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer"
                    >
                      Transactions
                    </button>
                  </div>
                ))}
                {(accountingEventsQuery.data?.results ?? []).length === 0 && (
                  <div className="p-3 text-center text-xs text-gray-400">No recent accounting events.</div>
                )}
              </div>
            </div>
          </div>
        )}

        {pool === 'inventory' && (
          <div className="divide-y divide-[#f0e7df] rounded-xl border border-[#efe7df] dark:divide-zinc-800 dark:border-zinc-800">
            {activeProducts.slice(0, 8).map((p) => (
              <div key={p.id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 font-bold text-gray-950 dark:text-white">
                    <span className="truncate">{p.name}</span>
                    {p.category_name && (
                      <span className="rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[9px] font-extrabold uppercase text-sky-700 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300">
                        {p.category_name}
                      </span>
                    )}
                  </div>
                  <div className="text-[10px] text-gray-500">
                    Stock: {p.stock_qty} {p.unit} · Purchase {formatMoney(p.purchase_price)} · Retail {formatMoney(p.retail_price)}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    selectAction(ENTRY_ACTIONS.find((a) => a.id === 'stock_in')!);
                    updateField('product_id', p.id);
                    if (mobile) setMobileFormOpen(true);
                  }}
                  className="shrink-0 rounded-lg border border-[#e2d8ce] px-2.5 py-1 text-[10px] font-bold hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer"
                >
                  Stock In
                </button>
              </div>
            ))}
            {activeProducts.length === 0 && (
              <div className="p-3 text-center text-xs text-gray-400">No inventory products recorded yet.</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
