import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowRightLeft, Pencil, Plus, ReceiptText, RefreshCw, Users, X } from 'lucide-react';
import { CustomerVehicleBillModal } from './CustomerVehicleBillModal';
import { EditCustomerVehicleModal } from './EditCustomerVehicleModal';
import { MoveVehicleBranchModal } from './MoveVehicleBranchModal';
import { GarageReceiptCorrection } from './GarageReceiptCorrection';
import { VehicleWorkModal } from './VehicleWorkModal';
import {
  garageApi,
  GarageCustomerCost,
  GarageJob,
} from '../../api/garageApi';
import { VehicleRegisterRow } from '../../api/phase5Api';
import {
  AccountingAccount,
  accountingAccounts,
  accountingCategories,
} from '../../api/accountingApi';
import { useInventoryProducts } from '../../api/inventoryQueries';
import { ApiError } from '../../api/apiError';
import {
  computeInventoryTotal,
  EMPTY_INVENTORY_ATTACHMENT,
  InventoryAttachmentSection,
  InventoryAttachmentState,
} from './InventoryAttachmentSection';
import { SmartCategorySelect } from './SmartCategorySelect';
import { SupplierSelectField } from './SupplierSelectField';
import { VehicleImageSlot } from './VehicleImageSlot';
import {
  LOCKED_TABLE_TBODY_CLASS,
  LOCKED_TABLE_THEAD_CLASS,
  LockedTableShell,
} from './LockedTableShell';

interface CostDraftRow {
  localId: string;
  mode: 'manual' | 'inventory';
  category_id: string;
  description: string;
  amount: string;
  reference: string;
  supplier_id: string;
  inventory: InventoryAttachmentState;
}

type InlineAction =
  | { kind: 'pay'; cost: GarageCustomerCost }
  | { kind: 'refund'; cost: GarageCustomerCost }
  | { kind: 'correct'; cost: GarageCustomerCost }
  | { kind: 'cancel'; cost: GarageCustomerCost }
  | { kind: 'supplierReturn'; cost: GarageCustomerCost }
  | { kind: 'charge' }
  | { kind: 'receipt' };

function makeCostDraftRow(mode: 'manual' | 'inventory' = 'manual'): CostDraftRow {
  return {
    localId: `gc-row-${Math.random().toString(36).slice(2, 10)}-${Date.now()}`,
    mode,
    category_id: '',
    description: '',
    amount: '',
    reference: '',
    supplier_id: '',
    inventory: EMPTY_INVENTORY_ATTACHMENT,
  };
}

import { istDateTimeLocal, istLocalToIso, shiftIstDateTimeLocal } from '../../utils/istDate';
import { formatPaiseDecimal, parseStrictPaise } from '../../utils/money';

function localDateTime(): string {
  return istDateTimeLocal();
}

function toIso(value: string): string {
  return istLocalToIso(value);
}

function formatMoney(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '₹0.00';
  const [rawWhole, decimals = '00'] = String(value).replace(/,/g, '').split('.');
  const negative = rawWhole.startsWith('-');
  const whole = negative ? rawWhole.slice(1) : rawWhole;
  const tail = whole.slice(-3);
  const head = whole.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',');
  return `₹${negative ? '-' : ''}${head ? `${head},` : ''}${tail}.${decimals.padEnd(2, '0').slice(0, 2)}`;
}

function formatDateTime(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(parsed);
}

function moneyCents(value: string): bigint {
  const normalized = value.trim().replace(/,/g, '');
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(normalized);
  if (!match) throw new Error('Enter a valid amount with up to two decimal places.');
  return BigInt(match[1]) * 100n + BigInt((match[2] ?? '').padEnd(2, '0'));
}

function moneyFromCents(value: bigint): string {
  if (value < 0n) return '0.00';
  return `${value / 100n}.${String(value % 100n).padStart(2, '0')}`;
}

function isPositiveMoney(value: string): boolean {
  try {
    return moneyCents(value) > 0n;
  } catch {
    return false;
  }
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    const fieldMessages = Object.values(error.fieldErrors).flat().filter(Boolean);
    if (fieldMessages.length > 0) return fieldMessages.join(' ');
    return error.message;
  }
  return error instanceof Error ? error.message : 'The request could not be completed. Try again.';
}

export interface CustomerVehicleWorkspaceModalProps {
  companyId: string;
  userId: string;
  vehicle: VehicleRegisterRow;
  garageModuleOn: boolean;
  accountingModuleOn: boolean;
  canWrite: boolean;
  canManageCategories: boolean;
  initialJobId?: string | null;
  highlightAction?: 'set_charge' | 'add_receipt' | null;
  onClose: () => void;
  onRefreshRegister: () => Promise<void>;
}

export const CustomerVehicleWorkspaceModal: React.FC<CustomerVehicleWorkspaceModalProps> = ({
  companyId,
  userId,
  vehicle,
  garageModuleOn,
  accountingModuleOn,
  canWrite,
  canManageCategories,
  initialJobId = null,
  highlightAction = null,
  onClose,
  onRefreshRegister,
}) => {
  const queryClient = useQueryClient();
  const [addExpenseOpen, setAddExpenseOpen] = useState(false);
  const [draftRows, setDraftRows] = useState<CostDraftRow[]>(() => [makeCostDraftRow('manual')]);
  const [inlineAction, setInlineAction] = useState<InlineAction | null>(null);
  const [actionAccountId, setActionAccountId] = useState('');
  const [actionAmount, setActionAmount] = useState('');
  const [actionDiscount, setActionDiscount] = useState('');
  const [actionDiscountReason, setActionDiscountReason] = useState('');
  const [actionDescription, setActionDescription] = useState('');
  const [actionCategoryId, setActionCategoryId] = useState('');
  const [actionRef, setActionRef] = useState('');
  const [actionReason, setActionReason] = useState('');
  const [actionDate, setActionDate] = useState(localDateTime);
  const [excessCatId, setExcessCatId] = useState('');
  const [excessDesc, setExcessDesc] = useState('');
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [printOpen, setPrintOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [moveOpen, setMoveOpen] = useState(false);
  const [workersOpen, setWorkersOpen] = useState(false);
  const [receiptBusy, setReceiptBusy] = useState(false);
  const [activeHighlight, setActiveHighlight] = useState<'set_charge' | 'add_receipt' | null>(highlightAction);
  const setChargeBtnRef = useRef<HTMLButtonElement | null>(null);
  const addReceiptBtnRef = useRef<HTMLButtonElement | null>(null);
  const reopenBtnRef = useRef<HTMLButtonElement | null>(null);
  const [displayVehicle, setDisplayVehicle] = useState({
    registration: vehicle.registration,
    model: vehicle.model,
    image_url: vehicle.image_url ?? null,
  });

  useEffect(() => {
    setDisplayVehicle({
      registration: vehicle.registration,
      model: vehicle.model,
      image_url: vehicle.image_url ?? null,
    });
  }, [vehicle.id, vehicle.registration, vehicle.model, vehicle.image_url]);

  const jobsQuery = useQuery({
    queryKey: ['garage', userId, companyId, 'customer-vehicle-jobs', vehicle.id],
    queryFn: ({ signal }) =>
      garageApi.jobs(companyId, 1, signal, {
        context: 'EXTERNAL_CUSTOMER',
        search: displayVehicle.registration,
      }),
    enabled: Boolean(companyId && userId),
    retry: false,
  });

  useEffect(() => {
    setActiveHighlight(highlightAction);
  }, [highlightAction, initialJobId, vehicle.id]);

  const activeJob: GarageJob | null = useMemo(() => {
    const matching = (jobsQuery.data?.results ?? []).filter(
      (job) => job.vehicle_id === vehicle.id && job.context === 'EXTERNAL_CUSTOMER',
    );
    if (initialJobId) {
      const exact = matching.find((job) => job.id === initialJobId);
      if (exact) return exact;
    }
    return matching.find((job) => job.status === 'OPEN') ?? matching[0] ?? null;
  }, [jobsQuery.data, vehicle.id, initialJobId]);

  const jobOpen = activeJob?.status === 'OPEN';
  const canSettle = canWrite && accountingModuleOn;
  const canManageJob = canWrite && garageModuleOn;

  const costsQuery = useQuery({
    queryKey: ['garage', userId, companyId, 'job-customer-costs', activeJob?.id ?? 'none'],
    queryFn: ({ signal }) => garageApi.customerCosts(companyId, activeJob!.id, 1, signal),
    enabled: Boolean(activeJob?.id),
    retry: false,
  });

  const receiptsQuery = useQuery({
    queryKey: ['garage', userId, companyId, 'job-receipts', activeJob?.id ?? 'none'],
    queryFn: ({ signal }) => garageApi.receipts(companyId, activeJob!.id, 1, signal),
    enabled: Boolean(activeJob?.id),
    retry: false,
  });

  const accountsQuery = useQuery({
    queryKey: ['companies', userId, companyId, 'accounting', 'accounts', 'customer-vehicle'],
    queryFn: ({ signal }) => accountingAccounts(companyId, signal),
    enabled: Boolean(companyId && accountingModuleOn),
    retry: false,
  });

  const categoriesQuery = useQuery({
    queryKey: ['companies', userId, companyId, 'accounting', 'categories', 'customer-vehicle'],
    queryFn: ({ signal }) => accountingCategories(companyId, signal),
    enabled: Boolean(companyId && accountingModuleOn),
    retry: false,
  });

  const branchProductsQuery = useInventoryProducts(
    userId,
    {
      companyId,
      branchId: vehicle.branch_id,
      isActive: true,
      page: 1,
    },
    { enabled: addExpenseOpen && Boolean(companyId && userId) },
  );

  const activeAccounts: AccountingAccount[] = useMemo(
    () => (accountsQuery.data ?? []).filter((acc) => acc.is_active),
    [accountsQuery.data],
  );
  const allCategories = categoriesQuery.data ?? [];

  useEffect(() => {
    if (!actionAccountId && activeAccounts.length === 1) {
      setActionAccountId(activeAccounts[0].id);
    }
  }, [activeAccounts, actionAccountId]);

  const branchProductsList = branchProductsQuery.data?.results ?? [];
  const rowCalcs = draftRows.map((row) => {
    const selectedProd =
      (row.inventory.selectedProduct?.id === row.inventory.productId
        ? row.inventory.selectedProduct
        : undefined) ?? branchProductsList.find((item) => item.id === row.inventory.productId);
    return computeInventoryTotal(
      selectedProd,
      row.inventory.quantity,
      row.inventory.priceType,
      row.inventory.fittingCharge,
    );
  });

  const hasAnyInvError = draftRows.some(
    (row, idx) =>
      (row.mode === 'inventory' || Boolean(row.inventory.productId)) &&
      Boolean(row.inventory.productId && rowCalcs[idx]?.stockError),
  );

  const draftGrandTotalCents = draftRows.reduce((sum, row, idx) => {
    const isInv = row.mode === 'inventory' || Boolean(row.inventory.productId);
    if (isInv) {
      const totalStr = rowCalcs[idx]?.totalStr;
      if (!totalStr) return sum;
      try {
        return sum + moneyCents(totalStr);
      } catch {
        return sum;
      }
    }
    try {
      return row.amount.trim() ? sum + moneyCents(row.amount) : sum;
    } catch {
      return sum;
    }
  }, 0n);

  const refreshWorkspace = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId] }),
      queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] }),
      queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId, 'accounting'] }),
      queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId, 'inventory'] }),
      onRefreshRegister(),
    ]);
  };

  const addExpensesMutation = useMutation({
    mutationFn: async () => {
      if (!activeJob) throw new Error('No Garage record found for this Customer Vehicle.');
      const buildItem = (row: CostDraftRow, index: number) => {
        const isInv = row.mode === 'inventory' || Boolean(row.inventory.productId);
        if (isInv) {
          if (!row.inventory.productId) {
            throw new Error(`Select an inventory product for item #${index + 1}.`);
          }
          return {
            description: row.description.trim(),
            ...(row.category_id ? { category_id: row.category_id } : {}),
            ...(row.reference.trim() ? { reference: row.reference.trim() } : {}),
            inventory_product_id: row.inventory.productId,
            inventory_quantity: row.inventory.quantity,
            inventory_price_type: row.inventory.priceType,
            fitting_charge: row.inventory.fittingCharge || '0.00',
          };
        }
        const amt = row.amount.trim();
        if (!amt || !isPositiveMoney(amt)) {
          throw new Error(`Enter a valid positive amount for item #${index + 1}.`);
        }
        return {
          description: row.description.trim(),
          ...(row.category_id ? { category_id: row.category_id } : {}),
          ...(row.reference.trim() ? { reference: row.reference.trim() } : {}),
          ...(row.supplier_id ? { supplier_id: row.supplier_id } : {}),
          amount: amt,
        };
      };

      if (draftRows.length === 1 && draftRows[0]?.reference.trim()) {
        return garageApi.customerCost(companyId, userId, activeJob.id, buildItem(draftRows[0], 0));
      }
      const items = draftRows.map((row, idx) => buildItem(row, idx));
      return garageApi.customerCostsBatch(companyId, userId, activeJob.id, items);
    },
    onSuccess: async () => {
      await refreshWorkspace();
      setAddExpenseOpen(false);
      setDraftRows([makeCostDraftRow('manual')]);
      setStatusMessage('Garage expenses saved.');
    },
  });

  const inlineMutation = useMutation({
    mutationFn: async () => {
      if (!activeJob || !inlineAction) throw new Error('Select an action first.');
      const isSettlement = inlineAction.kind === 'pay' || inlineAction.kind === 'receipt';
      if (isSettlement ? !canSettle : !canManageJob || !jobOpen) {
        throw new Error('This action is unavailable for the current job.');
      }
      switch (inlineAction.kind) {
        case 'pay':
          return garageApi.payCustomerCost(companyId, userId, activeJob.id, inlineAction.cost.id, {
            account_id: actionAccountId,
            amount: actionAmount.trim(),
            effective_at: toIso(actionDate),
          });
        case 'refund':
          return garageApi.refundCustomerCost(companyId, userId, activeJob.id, inlineAction.cost.id, {
            account_id: actionAccountId,
            amount: actionAmount.trim(),
            effective_at: toIso(actionDate),
            ...(excessCatId ? { excess_income_category_id: excessCatId } : {}),
            ...(excessDesc.trim() ? { excess_income_description: excessDesc.trim() } : {}),
          });
        case 'correct':
          return garageApi.correctCustomerCost(companyId, userId, activeJob.id, inlineAction.cost.id, {
            amount: actionAmount.trim(),
            description: actionDescription.trim(),
            category_id: actionCategoryId.trim() ? actionCategoryId.trim() : null,
            expected_version: inlineAction.cost.version,
            reason: actionReason.trim() || 'Cost updated',
          });
        case 'cancel':
          return garageApi.cancelCustomerCost(companyId, userId, activeJob.id, inlineAction.cost.id, {
            reason: actionReason.trim(),
          });
        case 'supplierReturn':
          return garageApi.supplierReturnCustomerCost(companyId, userId, activeJob.id, inlineAction.cost.id, {
            amount: actionAmount.trim(),
            reason: actionReason.trim(),
            ...(actionRef.trim() ? { reference: actionRef.trim() } : {}),
          });
        case 'charge': {
          const disc = actionDiscount.trim() && Number(actionDiscount) > 0 ? actionDiscount.trim() : '';
          const discReason = actionDiscountReason.trim();
          const chargeRef =
            actionRef.trim() ||
            ((activeJob.charge_version ?? 0) === 0
              ? `BILL-${activeJob.id.slice(0, 8).toUpperCase()}`
              : '');
          return garageApi.charge(companyId, userId, activeJob.id, {
            amount: actionAmount.trim(),
            ...(disc ? { discount_amount: disc } : {}),
            ...(discReason ? { discount_reason: discReason } : {}),
            expected_version: activeJob.charge_version ?? 0,
            reason: actionReason.trim() || 'Customer billing updated',
            ...(chargeRef ? { reference: chargeRef } : {}),
          });
        }
        case 'receipt':
          return garageApi.receipt(companyId, userId, activeJob.id, {
            account_id: actionAccountId,
            amount: actionAmount.trim(),
            reference: actionRef.trim(),
            effective_at: toIso(actionDate),
          });
      }
    },
    onSuccess: async () => {
      await refreshWorkspace();
      setInlineAction(null);
      setActionAmount('');
      setActionDiscount('');
      setActionDiscountReason('');
      setActionRef('');
      setActionReason('');
      setExcessCatId('');
      setExcessDesc('');
      setStatusMessage('Updated successfully.');
    },
  });

  const statusMutation = useMutation({
    mutationFn: (nextStatus: 'OPEN' | 'COMPLETED') => {
      if (!activeJob) throw new Error('No Garage record found.');
      return garageApi.setStatus(companyId, userId, activeJob.id, nextStatus, activeJob.status_version);
    },
    onSuccess: async () => {
      await refreshWorkspace();
      setStatusMessage('Vehicle status updated.');
    },
  });

  const openInlineAction = (action: InlineAction) => {
    inlineMutation.reset();
    setInlineAction(action);
    setActionDate(localDateTime());
    setActionReason('');
    setActionRef('');
    setExcessCatId('');
    setExcessDesc('');
    setActionAccountId(activeAccounts[0]?.id ?? '');
    if (action.kind === 'pay') {
      const payablePaise = parseStrictPaise(action.cost.payable) ?? 0n;
      setActionAmount(payablePaise > 0n ? formatPaiseDecimal(payablePaise) : action.cost.amount);
    } else if (action.kind === 'refund') {
      const paidPaise = parseStrictPaise(action.cost.paid) ?? 0n;
      const refundedPaise = parseStrictPaise(action.cost.refunded) ?? 0n;
      const netPaidPaise = paidPaise > refundedPaise ? paidPaise - refundedPaise : 0n;
      setActionAmount(netPaidPaise > 0n ? formatPaiseDecimal(netPaidPaise) : '0.00');
    } else if (action.kind === 'correct') {
      setActionAmount(action.cost.amount);
      setActionDescription(action.cost.description ?? '');
      setActionCategoryId(action.cost.category_id ?? '');
    } else if (action.kind === 'supplierReturn') {
      setActionAmount(action.cost.supplier_net_credit ?? action.cost.amount);
    } else if (action.kind === 'charge') {
      setActionAmount(activeJob?.customer_charge ?? '');
      setActionDiscount(activeJob?.customer_charge_discount ?? '');
      setActionDiscountReason(activeJob?.customer_charge_discount_reason ?? '');
      setActionRef(
        (activeJob?.charge_version ?? 0) === 0 && activeJob
          ? `BILL-${activeJob.id.slice(0, 8).toUpperCase()}`
          : '',
      );
    } else if (action.kind === 'receipt') {
      const outstandingPaise = parseStrictPaise(activeJob?.outstanding) ?? 0n;
      setActionAmount(outstandingPaise > 0n && activeJob?.outstanding ? activeJob.outstanding : '');
    } else {
      setActionAmount('');
    }
  };

  const costs = costsQuery.data?.results ?? [];
  const receipts = receiptsQuery.data?.results ?? [];
  const activeCostsTotalPaise = costs
    .filter((c) => !c.is_cancelled && !c.stock_returned)
    .reduce((sum, c) => sum + (parseStrictPaise(c.amount) ?? 0n), 0n);
  const hasCustomerCharge = activeJob?.customer_charge !== null && activeJob?.customer_charge !== undefined;
  const outstandingPaise = parseStrictPaise(activeJob?.outstanding) ?? 0n;
  const fallbackCostsTotalPaise = parseStrictPaise(activeJob?.customer_cost_total ?? vehicle.customer_cost_total) ?? 0n;
  const effectiveCostsTotalPaise = costsQuery.isSuccess ? activeCostsTotalPaise : fallbackCostsTotalPaise;
  const unbilledWithCosts = Boolean(activeJob && !hasCustomerCharge && effectiveCostsTotalPaise > 0n);
  const unpaidBill = Boolean(activeJob && hasCustomerCharge && outstandingPaise > 0n);
  const completeBlockedReason = jobOpen
    ? unbilledWithCosts
      ? 'Set Bill Charge and collect full payment before marking this job Completed.'
      : unpaidBill
        ? `Collect the remaining balance (${formatMoney(activeJob?.outstanding)}) before marking this job Completed.`
        : null
    : null;
  const highlightSetCharge = Boolean(
    activeHighlight === 'set_charge' && activeJob && !hasCustomerCharge && jobOpen,
  );
  const highlightReopenForCharge = Boolean(
    activeHighlight === 'set_charge' && activeJob && !hasCustomerCharge && !jobOpen,
  );
  const highlightAddReceipt = Boolean(
    activeHighlight === 'add_receipt' && activeJob && outstandingPaise > 0n,
  );

  useEffect(() => {
    if (!activeJob) return;
    const target = highlightSetCharge
      ? setChargeBtnRef.current
      : highlightReopenForCharge
        ? reopenBtnRef.current
        : highlightAddReceipt
          ? addReceiptBtnRef.current
          : null;
    if (target) {
      target.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
      target.focus?.({ preventScroll: true });
    }
  }, [activeJob, highlightSetCharge, highlightReopenForCharge, highlightAddReceipt]);
  const refundNetPaid = (() => {
    if (inlineAction?.kind !== 'refund') return '0.00';
    const paidPaise = parseStrictPaise(inlineAction.cost.paid) ?? 0n;
    const refundedPaise = parseStrictPaise(inlineAction.cost.refunded) ?? 0n;
    return formatPaiseDecimal(paidPaise > refundedPaise ? paidPaise - refundedPaise : 0n);
  })();
  const refundNeedsExcess =
    inlineAction?.kind === 'refund' &&
    Boolean(actionAmount.trim()) &&
    isPositiveMoney(actionAmount) &&
    moneyCents(actionAmount) > moneyCents(refundNetPaid);

  return (
    <>
      <div
        className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-black/45 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
        onMouseDown={(e) => {
          if (e.target === e.currentTarget && !receiptBusy && !inlineMutation.isPending && !addExpensesMutation.isPending) {
            onClose();
          }
        }}
      >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Customer vehicle workspace"
        className="my-auto flex max-h-[94vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-[#e5ddd4] bg-white shadow-2xl dark:border-zinc-700 dark:bg-zinc-900"
      >
        {/* Header */}
        <div className="shrink-0 border-b border-[#efe7df] bg-white px-4 py-3 dark:border-zinc-800 dark:bg-zinc-900 sm:px-5">
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <VehicleImageSlot
                imageUrl={displayVehicle.image_url}
                alt={`${displayVehicle.registration} ${displayVehicle.model}`}
                size="thumbnail"
                interactive={false}
                enableLightbox
              />
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] font-extrabold uppercase tracking-widest text-[var(--theme-primary)]">
                    Customer Vehicle · Garage Only
                  </span>
                  <span className="rounded-full border border-[#e2d8ce] bg-[#fcfaf8] px-2 py-0.5 text-[9px] font-extrabold uppercase text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200">
                    {activeJob?.status === 'COMPLETED' ? 'Completed' : 'In Service'}
                  </span>
                  {activeJob && activeJob.branch_id !== vehicle.branch_id && (
                    <span className="rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[9px] font-extrabold text-sky-800 dark:border-sky-800 dark:bg-sky-950/50 dark:text-sky-200">
                      Location: {vehicle.branch_name} · Opened: {activeJob.branch_name}
                    </span>
                  )}
                </div>
                <h2 className="mt-0.5 truncate text-sm font-extrabold text-gray-950 dark:text-white">
                  {displayVehicle.registration} · {displayVehicle.model}{' '}
                  <span className="text-xs font-medium text-gray-500">· {vehicle.branch_name}</span>
                </h2>
                <p className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">
                  Customer: {activeJob?.contact_name || vehicle.customer_contact || vehicle.person || '—'}
                  {activeJob?.contact_phone || vehicle.customer_phone
                    ? ` · ${activeJob?.contact_phone || vehicle.customer_phone}`
                    : ''}
                </p>
              </div>
            </div>

            <button
              type="button"
              aria-label="Close customer vehicle workspace"
              onClick={onClose}
              className="shrink-0 rounded-full border border-[#e2d8ce] p-1.5 text-gray-600 hover:bg-gray-100 dark:border-zinc-700 dark:text-gray-300 dark:hover:bg-zinc-800 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            {activeJob && canManageJob && (
              <>
                <button
                  type="button"
                  disabled={!jobOpen}
                  onClick={() => {
                    addExpensesMutation.reset();
                    setDraftRows([makeCostDraftRow('manual')]);
                    setAddExpenseOpen((prev) => !prev);
                  }}
                  className="inline-flex h-8 items-center gap-1 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                >
                  <Plus className="h-3.5 w-3.5" /> Add expense
                </button>
                <button
                  ref={setChargeBtnRef}
                  type="button"
                  disabled={!jobOpen}
                  data-highlighted-action={highlightSetCharge ? 'true' : undefined}
                  onClick={() => {
                    if (activeHighlight === 'set_charge') setActiveHighlight(null);
                    openInlineAction({ kind: 'charge' });
                  }}
                  className={
                    highlightSetCharge
                      ? 'relative inline-flex h-8 items-center gap-1.5 rounded-lg border-2 border-red-600 bg-red-600 px-3 text-xs font-extrabold text-white shadow-lg shadow-red-500/30 ring-4 ring-red-400/75 hover:bg-red-700 disabled:opacity-50 cursor-pointer'
                      : 'h-8 rounded-lg border border-[#e2d8ce] px-2.5 text-xs font-bold text-gray-800 disabled:opacity-50 dark:border-zinc-700 dark:text-gray-200 cursor-pointer'
                  }
                >
                  {highlightSetCharge && (
                    <span className="h-2 w-2 rounded-full bg-white animate-ping motion-reduce:animate-none" aria-hidden="true" />
                  )}
                  <span>Set Charge</span>
                </button>
                <button
                  ref={reopenBtnRef}
                  type="button"
                  disabled={statusMutation.isPending || Boolean(completeBlockedReason)}
                  title={completeBlockedReason ?? undefined}
                  data-highlighted-action={highlightReopenForCharge ? 'true' : undefined}
                  onClick={() => {
                    if (highlightReopenForCharge) setActiveHighlight(null);
                    statusMutation.mutate(jobOpen ? 'COMPLETED' : 'OPEN');
                  }}
                  className={
                    highlightReopenForCharge
                      ? 'relative inline-flex h-8 items-center gap-1.5 rounded-lg border-2 border-red-600 bg-red-600 px-3 text-xs font-extrabold text-white shadow-lg shadow-red-500/30 ring-4 ring-red-400/75 hover:bg-red-700 disabled:opacity-50 cursor-pointer'
                      : 'h-8 rounded-lg border border-[#e2d8ce] px-2.5 text-xs font-bold text-gray-700 disabled:opacity-50 dark:border-zinc-700 dark:text-gray-300 cursor-pointer'
                  }
                >
                  {highlightReopenForCharge && (
                    <span className="h-2 w-2 rounded-full bg-white animate-ping motion-reduce:animate-none" aria-hidden="true" />
                  )}
                  <span>{jobOpen ? 'Mark Completed' : 'Reopen'}</span>
                </button>
              </>
            )}
            {activeJob && canSettle && (
              <button
                ref={addReceiptBtnRef}
                type="button"
                disabled={outstandingPaise <= 0n}
                data-highlighted-action={highlightAddReceipt ? 'true' : undefined}
                onClick={() => {
                  if (activeHighlight === 'add_receipt') setActiveHighlight(null);
                  openInlineAction({ kind: 'receipt' });
                }}
                className={
                  highlightAddReceipt
                    ? 'relative inline-flex h-8 items-center gap-1.5 rounded-lg border-2 border-red-600 bg-red-600 px-3 text-xs font-extrabold text-white shadow-lg shadow-red-500/30 ring-4 ring-red-400/75 hover:bg-red-700 disabled:opacity-50 cursor-pointer'
                    : 'h-8 rounded-lg border border-[#e2d8ce] px-2.5 text-xs font-bold text-gray-800 disabled:opacity-50 dark:border-zinc-700 dark:text-gray-200 cursor-pointer'
                }
              >
                {highlightAddReceipt && (
                  <span className="h-2 w-2 rounded-full bg-white animate-ping motion-reduce:animate-none" aria-hidden="true" />
                )}
                <span>Add Receipt</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => setWorkersOpen(true)}
              className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] px-2.5 text-xs font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
            >
              <Users className="h-3.5 w-3.5" />
              Workers
            </button>
            {canManageJob && (
              <>
                <button
                  type="button"
                  onClick={() => setEditOpen(true)}
                  className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] px-2.5 text-xs font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                >
                  <Pencil className="h-3.5 w-3.5" />
                  Edit Vehicle
                </button>
                <button
                  type="button"
                  onClick={() => setMoveOpen(true)}
                  className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] px-2.5 text-xs font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                >
                  <ArrowRightLeft className="h-3.5 w-3.5" />
                  Move Branch
                </button>
              </>
            )}
            {activeJob && (
              <button
                type="button"
                onClick={() => setPrintOpen(true)}
                className="inline-flex h-8 items-center gap-1 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white hover:bg-black dark:bg-white dark:text-black cursor-pointer"
              >
                <ReceiptText className="h-3.5 w-3.5" />
                Bill
              </button>
            )}
          </div>

          {(highlightSetCharge || highlightReopenForCharge || highlightAddReceipt) && (
            <div
              role="alert"
              className="mt-2.5 flex items-center justify-between gap-2 rounded-xl border-2 border-red-400 bg-red-50 px-3 py-2 text-xs font-bold text-red-900 dark:border-red-700 dark:bg-red-950/45 dark:text-red-100"
            >
              <span>
                {highlightSetCharge
                  ? canManageJob
                    ? 'Action needed: Bill charge is not set yet. Click "Set Charge" highlighted in red above.'
                    : 'Action needed: Bill charge is not set yet. Ask an authorized user to set the Bill Charge.'
                  : highlightReopenForCharge
                    ? canManageJob
                      ? 'Action needed: This job is Completed without a Bill Charge. Click "Reopen" highlighted in red above, then click "Set Charge".'
                      : 'Action needed: This job is Completed without a Bill Charge. Ask an authorized user to reopen and set the Bill Charge.'
                    : canSettle
                      ? 'Action needed: Customer bill has an unpaid balance. Click "Add Receipt" highlighted in red above.'
                      : 'Action needed: Customer bill has an unpaid balance. Ask an authorized user to record the receipt.'}
              </span>
              <button
                type="button"
                aria-label="Dismiss action highlight"
                onClick={() => setActiveHighlight(null)}
                className="shrink-0 rounded-md p-1 text-red-700 hover:bg-red-100 dark:text-red-200 dark:hover:bg-red-900/50 cursor-pointer"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {/* 4-Card KPI Summary */}
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="rounded-xl border border-[#efe7df] bg-[#faf7f4]/60 px-3 py-2 dark:border-zinc-800 dark:bg-zinc-950/40">
              <div className="text-[10px] font-bold uppercase text-gray-400">Garage Expenses</div>
              <div className="mt-0.5 text-sm font-extrabold tabular-nums text-gray-950 dark:text-white">
                {formatMoney(costs.length ? formatPaiseDecimal(activeCostsTotalPaise) : vehicle.customer_cost_total ?? '0.00')}
              </div>
            </div>
            <div
              className={
                highlightSetCharge || highlightReopenForCharge
                  ? 'rounded-xl border-2 border-red-400 bg-red-50/75 px-3 py-2 dark:border-red-700 dark:bg-red-950/35'
                  : 'rounded-xl border border-[#efe7df] bg-[#faf7f4]/60 px-3 py-2 dark:border-zinc-800 dark:bg-zinc-950/40'
              }
            >
              <div className={highlightSetCharge || highlightReopenForCharge ? 'text-[10px] font-bold uppercase text-red-700 dark:text-red-300' : 'text-[10px] font-bold uppercase text-gray-400'}>Customer Charge</div>
              <div className="mt-0.5 text-sm font-extrabold tabular-nums text-gray-950 dark:text-white">
                {activeJob?.customer_charge ? formatMoney(activeJob.customer_charge) : vehicle.customer_charge_total ? formatMoney(vehicle.customer_charge_total) : '—'}
              </div>
            </div>
            <div className="rounded-xl border border-[#efe7df] bg-[#faf7f4]/60 px-3 py-2 dark:border-zinc-800 dark:bg-zinc-950/40">
              <div className="text-[10px] font-bold uppercase text-gray-400">Received</div>
              <div className="mt-0.5 text-sm font-extrabold tabular-nums text-emerald-700 dark:text-emerald-400">
                {formatMoney(activeJob?.received ?? vehicle.customer_received_total ?? '0.00')}
              </div>
            </div>
            <div
              className={
                highlightAddReceipt
                  ? 'rounded-xl border-2 border-red-400 bg-red-50/75 px-3 py-2 dark:border-red-700 dark:bg-red-950/35'
                  : 'rounded-xl border border-[#efe7df] bg-[#faf7f4]/60 px-3 py-2 dark:border-zinc-800 dark:bg-zinc-950/40'
              }
            >
              <div className={highlightAddReceipt ? 'text-[10px] font-bold uppercase text-red-700 dark:text-red-300' : 'text-[10px] font-bold uppercase text-gray-400'}>Balance Due</div>
              <div className={highlightAddReceipt ? 'mt-0.5 text-sm font-extrabold tabular-nums text-red-700 dark:text-red-300' : 'mt-0.5 text-sm font-extrabold tabular-nums text-[var(--theme-primary)]'}>
                {formatMoney(activeJob?.outstanding ?? vehicle.customer_outstanding_total ?? '0.00')}
              </div>
            </div>
          </div>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 space-y-3 overflow-y-auto p-4 sm:p-5">
          {statusMessage && (
            <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
              {statusMessage}
            </div>
          )}
          {statusMutation.error && (
            <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
              {errorText(statusMutation.error)}
            </div>
          )}

          {jobsQuery.isLoading && (
            <div role="status" className="py-4 text-center text-xs text-gray-500">
              Loading customer vehicle expenses…
            </div>
          )}

          {!jobsQuery.isLoading && !activeJob && (
            <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
              No active Garage intake record found for this vehicle.
            </div>
          )}

          {activeJob && !jobOpen && (
            <div role="status" className="rounded-xl border border-blue-100 bg-blue-50/70 px-3 py-2 text-xs text-blue-800 dark:border-blue-900 dark:bg-blue-950/20 dark:text-blue-200">
              This Customer Vehicle is marked Completed. Reopen it to add new expenses.
            </div>
          )}

          {/* Multi-Line Add Expense Composer */}
          {addExpenseOpen && activeJob && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                addExpensesMutation.mutate();
              }}
              className="space-y-3 rounded-2xl border border-[#e2d8ce] bg-[#fcfaf8] p-4 dark:border-zinc-700 dark:bg-zinc-950/60"
            >
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h3 className="text-xs font-extrabold text-gray-950 dark:text-white">
                    Add Customer Vehicle Expenses (Garage Only)
                  </h3>
                  <p className="text-[11px] text-gray-500">
                    Add one or more manual expenses and inventory parts together. Recorded directly under Garage — never linked to any Investor.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setAddExpenseOpen(false)}
                  className="rounded-lg px-2 py-1 text-xs font-bold text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800"
                >
                  Close
                </button>
              </div>

              {addExpensesMutation.error && (
                <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
                  {errorText(addExpensesMutation.error)}
                </div>
              )}

              <div className="space-y-2.5">
                {draftRows.map((row, idx) => {
                  const isInvRow = row.mode === 'inventory' || Boolean(row.inventory.productId);
                  const rowCalc = rowCalcs[idx];
                  const updateRow = (updater: (prev: CostDraftRow) => CostDraftRow) => {
                    setDraftRows((prev) =>
                      prev.map((item) => (item.localId === row.localId ? updater(item) : item)),
                    );
                  };
                  return (
                    <div
                      key={row.localId}
                      className="rounded-xl border border-[#e2d8ce] bg-white p-3 dark:border-zinc-700 dark:bg-zinc-900"
                    >
                      <div className="mb-2 flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] font-extrabold text-gray-700 dark:text-gray-200">
                            Item #{idx + 1}
                          </span>
                          <div className="inline-flex rounded-lg border border-[#e2d8ce] bg-[#faf7f4] p-0.5 text-[10px] font-bold dark:border-zinc-700 dark:bg-zinc-950">
                            <button
                              type="button"
                              onClick={() =>
                                updateRow((r) => ({
                                  ...r,
                                  mode: 'manual',
                                  inventory: EMPTY_INVENTORY_ATTACHMENT,
                                }))
                              }
                              className={`rounded-md px-2 py-0.5 ${!isInvRow ? 'bg-[#18181b] text-white dark:bg-white dark:text-black' : 'text-gray-600 dark:text-gray-300'}`}
                            >
                              Manual Expense
                            </button>
                            <button
                              type="button"
                              onClick={() => updateRow((r) => ({ ...r, mode: 'inventory', amount: '', supplier_id: '' }))}
                              className={`rounded-md px-2 py-0.5 ${isInvRow ? 'bg-[#18181b] text-white dark:bg-white dark:text-black' : 'text-gray-600 dark:text-gray-300'}`}
                            >
                              Inventory Part
                            </button>
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          {isInvRow && rowCalc?.totalStr && (
                            <span className="text-xs font-extrabold tabular-nums text-gray-900 dark:text-white">
                              {formatMoney(rowCalc.totalStr)}
                            </span>
                          )}
                          {draftRows.length > 1 && (
                            <button
                              type="button"
                              aria-label={`Remove expense item ${idx + 1}`}
                              onClick={() =>
                                setDraftRows((prev) => prev.filter((item) => item.localId !== row.localId))
                              }
                              className="rounded-md border border-[#e2d8ce] px-2 py-0.5 text-[10px] font-bold text-red-600 hover:bg-red-50 dark:border-zinc-700 dark:text-red-400"
                            >
                              Remove
                            </button>
                          )}
                        </div>
                      </div>

                      {isInvRow && (
                        <div className="mb-2">
                          <InventoryAttachmentSection
                            companyId={companyId}
                            userId={userId}
                            branchId={vehicle.branch_id}
                            value={row.inventory}
                            onChange={(nextInv) =>
                              updateRow((r) => ({
                                ...r,
                                mode: nextInv.productId ? 'inventory' : r.mode,
                                inventory: nextInv,
                              }))
                            }
                            disabled={addExpensesMutation.isPending}
                            idPrefix={`customer-vehicle-inv-${idx}`}
                          />
                        </div>
                      )}

                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                        <SmartCategorySelect
                          companyId={companyId}
                          userId={userId}
                          kind="GARAGE_COST"
                          label="Garage cost category (optional)"
                          categories={allCategories}
                          canManage={canManageCategories && accountingModuleOn}
                          disabled={addExpensesMutation.isPending}
                          value={row.category_id}
                          onChange={(categoryId, categoryLabel) => {
                            updateRow((r) => ({
                              ...r,
                              category_id: categoryId,
                              ...(categoryLabel && !r.description ? { description: categoryLabel } : {}),
                            }));
                          }}
                          placeholder="Search or add garage category..."
                        />
                        {!isInvRow && (
                          <label className="flex min-w-0 flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                            <span>Amount (₹) *</span>
                            <input
                              required
                              type="text"
                              inputMode="decimal"
                              placeholder="0.00"
                              value={row.amount}
                              onChange={(e) => {
                                const val = e.target.value;
                                updateRow((r) => ({ ...r, amount: val }));
                              }}
                              className="h-10 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                            />
                          </label>
                        )}
                        <label className="flex min-w-0 flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                          <span>Description (optional)</span>
                          <input
                            type="text"
                            maxLength={500}
                            placeholder="e.g. Denting, oil change, brake pad"
                            value={row.description}
                            onChange={(e) => {
                              const val = e.target.value;
                              updateRow((r) => ({ ...r, description: val }));
                            }}
                            className="h-10 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                          />
                        </label>
                      </div>
                      {!isInvRow && (
                        <div className="mt-2.5">
                          <SupplierSelectField
                            userId={userId}
                            companyId={companyId}
                            branchId={activeJob.branch_id}
                            value={row.supplier_id}
                            onChange={(supId) => updateRow((r) => ({ ...r, supplier_id: supId }))}
                            disabled={addExpensesMutation.isPending}
                          />
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-dashed border-[#d9cec2] bg-white px-3 py-2 dark:border-zinc-700 dark:bg-zinc-900">
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={addExpensesMutation.isPending || draftRows.length >= 50}
                    onClick={() => setDraftRows((prev) => [...prev, makeCostDraftRow('manual')])}
                    className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-[11px] font-bold text-gray-800 hover:bg-gray-50 disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-200 cursor-pointer"
                  >
                    <Plus className="h-3.5 w-3.5" /> Add Expense
                  </button>
                  <button
                    type="button"
                    disabled={addExpensesMutation.isPending || draftRows.length >= 50}
                    onClick={() => setDraftRows((prev) => [...prev, makeCostDraftRow('inventory')])}
                    className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-[11px] font-bold text-gray-800 hover:bg-gray-50 disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-200 cursor-pointer"
                  >
                    <Plus className="h-3.5 w-3.5" /> Add Inventory Part
                  </button>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs font-extrabold tabular-nums text-gray-900 dark:text-white">
                    {draftRows.length} {draftRows.length === 1 ? 'item' : 'items'} · Total{' '}
                    {formatMoney(moneyFromCents(draftGrandTotalCents))}
                  </span>
                  <button
                    type="submit"
                    disabled={addExpensesMutation.isPending || hasAnyInvError}
                    className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#18181b] px-3.5 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                  >
                    {addExpensesMutation.isPending && <RefreshCw className="h-3.5 w-3.5 animate-spin" />}
                    {addExpensesMutation.isPending
                      ? 'Saving…'
                      : draftRows.length > 1
                        ? `Save All (${draftRows.length})`
                        : 'Save'}
                  </button>
                </div>
              </div>
            </form>
          )}

          {/* Inline Action Form (Pay / Refund / Correct / Cancel / Charge / Receipt) */}
          {inlineAction && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                inlineMutation.mutate();
              }}
              className="space-y-2.5 rounded-2xl border border-[#e2d8ce] bg-[#fcfaf8] p-3.5 dark:border-zinc-700 dark:bg-zinc-950/60"
            >
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-extrabold text-gray-950 dark:text-white">
                  {inlineAction.kind === 'pay' && `Pay expense: ${inlineAction.cost.description || inlineAction.cost.reference}`}
                  {inlineAction.kind === 'refund' && `Refund expense: ${inlineAction.cost.description || inlineAction.cost.reference}`}
                  {inlineAction.kind === 'correct' && `Correct expense: ${inlineAction.cost.description || inlineAction.cost.reference}`}
                  {inlineAction.kind === 'cancel' && `Delete expense: ${inlineAction.cost.description || inlineAction.cost.reference}`}
                  {inlineAction.kind === 'supplierReturn' && `Supplier return (${inlineAction.cost.supplier_name ?? 'shop'}): ${inlineAction.cost.description || inlineAction.cost.reference}`}
                  {inlineAction.kind === 'charge' && 'Set Customer Bill Charge'}
                  {inlineAction.kind === 'receipt' && 'Record Customer Payment Receipt'}
                </h3>
                <button
                  type="button"
                  onClick={() => setInlineAction(null)}
                  className="text-xs font-bold text-gray-500 hover:text-gray-800"
                >
                  Cancel
                </button>
              </div>
              {inlineMutation.error && (
                <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
                  {errorText(inlineMutation.error)}
                </div>
              )}
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                {['pay', 'refund', 'receipt'].includes(inlineAction.kind) && (
                  <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                    <span>Cash / Bank account *</span>
                    <select
                      required
                      value={actionAccountId}
                      onChange={(e) => setActionAccountId(e.target.value)}
                      className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    >
                      <option value="">Select…</option>
                      {activeAccounts.map((acc) => (
                        <option key={acc.id} value={acc.id}>
                          {acc.label} · {acc.account_type}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {inlineAction.kind !== 'cancel' && (
                  <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                    <span>Amount (₹) *</span>
                    <input
                      required
                      type="text"
                      inputMode="decimal"
                      value={actionAmount}
                      onChange={(e) => setActionAmount(e.target.value)}
                      className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    />
                  </label>
                )}
                {inlineAction.kind === 'correct' && (
                  <>
                    <SmartCategorySelect
                      companyId={companyId}
                      userId={userId}
                      kind="GARAGE_COST"
                      label="Garage cost category (optional)"
                      allowClear
                      categories={allCategories}
                      canManage={canManageCategories && accountingModuleOn}
                      value={actionCategoryId}
                      onChange={(categoryId) => setActionCategoryId(categoryId)}
                      placeholder="Search or add garage category..."
                    />
                    <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                      <span>Description</span>
                      <input
                        type="text"
                        maxLength={500}
                        value={actionDescription}
                        onChange={(e) => setActionDescription(e.target.value)}
                        className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                      />
                    </label>
                  </>
                )}
                {inlineAction.kind === 'charge' && (activeJob?.charge_version ?? 0) === 0 && (
                  <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                    <span>Bill / Voucher reference</span>
                    <input
                      type="text"
                      maxLength={200}
                      value={actionRef}
                      onChange={(e) => setActionRef(e.target.value)}
                      placeholder={activeJob ? `BILL-${activeJob.id.slice(0, 8).toUpperCase()}` : 'BILL-...'}
                      className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    />
                  </label>
                )}
                {inlineAction.kind === 'receipt' && (
                  <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                    <span>Receipt reference *</span>
                    <input
                      required
                      type="text"
                      value={actionRef}
                      onChange={(e) => setActionRef(e.target.value)}
                      placeholder="UPI / cash voucher"
                      className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    />
                  </label>
                )}
                {['correct', 'cancel', 'charge', 'supplierReturn'].includes(inlineAction.kind) && (
                  <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                    <span>
                      {inlineAction.kind === 'supplierReturn'
                        ? 'Return reason * (min 3 chars)'
                        : inlineAction.kind === 'charge' || inlineAction.kind === 'correct'
                          ? 'Reason (optional)'
                          : 'Reason *'}
                    </span>
                    <input
                      required={inlineAction.kind !== 'charge' && inlineAction.kind !== 'correct'}
                      type="text"
                      value={actionReason}
                      onChange={(e) => setActionReason(e.target.value)}
                      className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    />
                  </label>
                )}
                {inlineAction.kind === 'charge' && (
                  <>
                    <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                      <span>Discount (₹, optional)</span>
                      <input
                        type="number"
                        min="0"
                        step="0.01"
                        placeholder="0.00"
                        value={actionDiscount}
                        onChange={(e) => setActionDiscount(e.target.value)}
                        className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                      />
                    </label>
                    <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                      <span>Discount reason (optional)</span>
                      <input
                        type="text"
                        maxLength={500}
                        placeholder="Optional note"
                        value={actionDiscountReason}
                        onChange={(e) => setActionDiscountReason(e.target.value)}
                        className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                      />
                    </label>
                  </>
                )}
                {['pay', 'refund', 'receipt'].includes(inlineAction.kind) && (
                  <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300 sm:col-span-2">
                    <span>Date &amp; Time</span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        aria-label="Previous day"
                        onClick={() => setActionDate((prev) => shiftIstDateTimeLocal(prev, -1))}
                        className="h-9 shrink-0 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs font-bold hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:bg-zinc-800 cursor-pointer"
                      >
                        ‹ Prev
                      </button>
                      <input
                        type="datetime-local"
                        value={actionDate}
                        onClick={(e) => {
                          try {
                            (e.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.();
                          } catch {}
                        }}
                        onChange={(e) => {
                          if (e.target.value) setActionDate(e.target.value);
                        }}
                        className="h-9 min-w-[170px] flex-1 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs [color-scheme:light] dark:border-zinc-700 dark:bg-zinc-900 dark:text-white dark:[color-scheme:dark]"
                      />
                      <button
                        type="button"
                        aria-label="Next day"
                        onClick={() => {
                          const next = shiftIstDateTimeLocal(actionDate, 1);
                          const now = localDateTime();
                          setActionDate(next > now ? now : next);
                        }}
                        className="h-9 shrink-0 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs font-bold hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:bg-zinc-800 cursor-pointer"
                      >
                        Next ›
                      </button>
                      <button
                        type="button"
                        onClick={() => setActionDate(localDateTime())}
                        className="h-9 shrink-0 rounded-lg border border-[var(--theme-primary)]/40 bg-[var(--theme-primary)]/10 px-2 text-xs font-bold text-[var(--theme-primary)] hover:bg-[var(--theme-primary)]/20 cursor-pointer"
                      >
                        Now
                      </button>
                    </div>
                  </label>
                )}
              </div>
              {refundNeedsExcess && (
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <SmartCategorySelect
                    companyId={companyId}
                    userId={userId}
                    kind="INCOME"
                    label="Excess Income category"
                    required
                    allowClear={false}
                    categories={allCategories}
                    canManage={canManageCategories && accountingModuleOn}
                    value={excessCatId}
                    onChange={setExcessCatId}
                  />
                  <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                    <span>Excess Income note *</span>
                    <input
                      required
                      type="text"
                      value={excessDesc}
                      onChange={(e) => setExcessDesc(e.target.value)}
                      className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    />
                  </label>
                </div>
              )}
              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={inlineMutation.isPending}
                  className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#18181b] px-3.5 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                >
                  {inlineMutation.isPending ? 'Saving…' : 'Confirm & Save'}
                </button>
              </div>
            </form>
          )}

          {/* Direct Garage Expenses Table */}
          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">
                Direct garage expenses
              </h3>
            </div>
            {costs.length > 0 ? (
              <LockedTableShell>
                <table className="w-full border-collapse text-left text-xs">
                  <thead className={LOCKED_TABLE_THEAD_CLASS}>
                    <tr>
                      <th className="px-3.5 py-2">Expense</th>
                      <th className="px-3.5 py-2">Allocation</th>
                      <th className="px-3.5 py-2">Status</th>
                      <th className="px-3.5 py-2 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                    {costs.map((cost) => {
                      const payablePaise = parseStrictPaise(cost.payable) ?? 0n;
                      const paidPaise = parseStrictPaise(cost.paid) ?? 0n;
                      const statusLabel = cost.is_cancelled
                        ? 'CANCELLED'
                        : cost.stock_returned
                          ? 'STOCK RETURNED'
                          : payablePaise <= 0n
                            ? 'PAID'
                            : paidPaise > 0n
                              ? 'PARTIAL'
                              : 'UNPAID';
                      return (
                        <tr key={cost.id} className="hover:bg-[var(--theme-primary-subtle)]">
                          <td className="px-3.5 py-2.5">
                            <div className="flex flex-wrap items-center gap-1.5 font-bold text-gray-950 dark:text-white">
                              <span>{cost.description || cost.reference}</span>
                              <span>· {formatMoney(cost.amount)}</span>
                              {cost.inventory_product_name && (
                                <span className="rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-[9px] font-bold text-blue-700 dark:border-blue-900 dark:bg-blue-950/30 dark:text-blue-300">
                                  {cost.inventory_product_name} × {cost.inventory_quantity}
                                </span>
                              )}
                              {cost.supplier_name && (
                                <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[9px] font-bold text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
                                  Credit: {cost.supplier_name}
                                  {Number(cost.supplier_return_total ?? 0) > 0 ? ` (Ret ${formatMoney(cost.supplier_return_total)})` : ''}
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 text-[10px] text-gray-400">
                              {formatDateTime(cost.created_at)} · Ref {cost.reference}
                            </div>
                          </td>
                          <td className="px-3.5 py-2.5 text-[11px] tabular-nums text-gray-600 dark:text-gray-300">
                            <div>
                              Payable {formatMoney(cost.payable)} · Paid {formatMoney(cost.paid)}
                            </div>
                            <div className="text-[10px] text-gray-400">
                              Garage / Company · Refunded {formatMoney(cost.refunded)}
                            </div>
                          </td>
                          <td className="px-3.5 py-2.5">
                            <span className="rounded-full bg-[#18181b] px-2 py-0.5 text-[9px] font-extrabold text-white dark:bg-white dark:text-black">
                              {statusLabel}
                            </span>
                          </td>
                          <td className="whitespace-nowrap px-3.5 py-2.5 text-right">
                            {!cost.is_cancelled && !cost.stock_returned && (canSettle || (canManageJob && jobOpen)) && (
                              <div className="inline-flex items-center gap-1">
                                {payablePaise > 0n && canSettle && (
                                  <button
                                    type="button"
                                    onClick={() => openInlineAction({ kind: 'pay', cost })}
                                    className="h-7 rounded-md bg-[#18181b] px-2.5 text-[10px] font-bold text-white dark:bg-white dark:text-black cursor-pointer"
                                  >
                                    Pay
                                  </button>
                                )}
                                {canManageJob && jobOpen && accountingModuleOn && (
                                  <button
                                    type="button"
                                    onClick={() => openInlineAction({ kind: 'refund', cost })}
                                    className="h-7 rounded-md border border-[#e2d8ce] px-2 text-[10px] font-bold dark:border-zinc-700 cursor-pointer"
                                  >
                                    Refund
                                  </button>
                                )}
                                {canManageJob && jobOpen && (
                                  <button
                                    type="button"
                                    onClick={() => openInlineAction({ kind: 'correct', cost })}
                                    className="h-7 rounded-md border border-[#e2d8ce] px-2 text-[10px] font-bold dark:border-zinc-700 cursor-pointer"
                                  >
                                    Correct
                                  </button>
                                )}
                                {canManageJob && jobOpen && !cost.inventory_product_id && cost.supplier_id && Number(cost.supplier_net_credit ?? 0) > 0 && (
                                  <button
                                    type="button"
                                    onClick={() => openInlineAction({ kind: 'supplierReturn', cost })}
                                    className="h-7 rounded-md border border-sky-200 bg-sky-50 px-2 text-[10px] font-bold text-sky-700 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300 cursor-pointer"
                                  >
                                    Return
                                  </button>
                                )}
                                {canManageJob && jobOpen && paidPaise === 0n && (
                                  <button
                                    type="button"
                                    onClick={() => openInlineAction({ kind: 'cancel', cost })}
                                    className="h-7 rounded-md border border-red-200 px-2 text-[10px] font-bold text-red-600 hover:bg-red-50 dark:border-red-900 dark:text-red-400 cursor-pointer"
                                  >
                                    Delete
                                  </button>
                                )}
                              </div>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </LockedTableShell>
            ) : (
              <p className="rounded-xl border border-[#efe7df] px-3.5 py-3 text-xs text-gray-500 dark:border-zinc-800">
                No garage expenses recorded yet. Click + Add expense above to add parts or repair costs.
              </p>
            )}
          </div>

          {/* Customer Receipts List */}
          {receipts.length > 0 && (
            <div>
              <h3 className="mb-1.5 text-xs font-extrabold text-gray-900 dark:text-white">
                Customer receipts
              </h3>
              <div className="divide-y divide-[#efe7df] rounded-xl border border-[#efe7df] dark:divide-zinc-800 dark:border-zinc-800">
                {receipts.map((rec) => (
                  <div key={rec.id} className="space-y-1.5 px-3.5 py-2 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <div className="font-bold text-gray-900 dark:text-white">
                          {rec.is_void ? 'Voided · ' : ''}{rec.reference}
                        </div>
                        <div className="text-[10px] text-gray-400">{formatDateTime(rec.effective_at)}</div>
                      </div>
                      <div className={`font-extrabold tabular-nums ${rec.is_void ? 'line-through text-gray-400' : 'text-emerald-700 dark:text-emerald-400'}`}>
                        {formatMoney(rec.amount)}
                      </div>
                    </div>
                    {activeJob && canWrite && !rec.is_void && (
                      <GarageReceiptCorrection
                        companyId={companyId}
                        userId={userId}
                        jobId={activeJob.id}
                        receipt={rec}
                        canCorrect={canSettle}
                        disabled={receiptBusy}
                        onBusyChange={setReceiptBusy}
                      />
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
      </div>
      {workersOpen && (
        <VehicleWorkModal
          companyId={companyId}
          userId={userId}
          canWrite={canWrite}
          initialVehicle={vehicle}
          onClose={() => setWorkersOpen(false)}
        />
      )}
      {printOpen && activeJob && (
        <CustomerVehicleBillModal
          companyId={companyId}
          userId={userId}
          jobId={activeJob.id}
          canWrite={canWrite}
          defaultCopy="customer"
          onClose={() => setPrintOpen(false)}
        />
      )}
      {editOpen && (
        <EditCustomerVehicleModal
          companyId={companyId}
          userId={userId}
          vehicle={{
            id: vehicle.id,
            registration: displayVehicle.registration,
            model: displayVehicle.model,
            image_url: displayVehicle.image_url,
          }}
          activeJob={
            activeJob
              ? {
                  id: activeJob.id,
                  contact_name: activeJob.contact_name,
                  contact_phone: activeJob.contact_phone,
                }
              : null
          }
          onSaved={(updated) => {
            setDisplayVehicle({
              registration: updated.registration,
              model: updated.model,
              image_url: updated.image_url,
            });
            setStatusMessage('Vehicle details updated.');
            void refreshWorkspace();
          }}
          onClose={() => setEditOpen(false)}
        />
      )}
      {moveOpen && (
        <MoveVehicleBranchModal
          companyId={companyId}
          userId={userId}
          vehicle={{
            id: vehicle.id,
            registration: displayVehicle.registration,
            model: displayVehicle.model,
            branch_id: vehicle.branch_id,
            branch_name: vehicle.branch_name,
          }}
          hasOpenJob={jobOpen}
          onMoved={() => {
            setStatusMessage('Vehicle moved to new branch.');
            void refreshWorkspace();
          }}
          onClose={() => setMoveOpen(false)}
        />
      )}
    </>
  );
};
