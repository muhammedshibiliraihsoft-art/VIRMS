import React, { useEffect, useMemo, useRef, useState } from 'react';
import { istDateString, istDateTimeLocal, istLocalToIso } from '../../utils/istDate';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, ChevronLeft, ChevronRight, Plus, ReceiptText, RefreshCw, SlidersHorizontal, Users, X } from 'lucide-react';
import { useAuth } from '../../auth/AuthContext';
import { useCanPresentBusinessWriteActions } from '../../auth/RolePresentationContext';

const StockSaleBillModal = React.lazy(() =>
  import('./StockSaleBillModal').then((module) => ({
    default: module.StockSaleBillModal,
  }))
);
const StockPurchaseBillModal = React.lazy(() =>
  import('./StockPurchaseBillModal').then((module) => ({
    default: module.StockPurchaseBillModal,
  }))
);
const VehicleWorkModal = React.lazy(() =>
  import('./VehicleWorkModal').then((module) => ({
    default: module.VehicleWorkModal,
  }))
);
import { GlassSelect } from './GlassSelect';
import { accountingAccounts, accountingCategories, AccountingAccount, AccountingCategory } from '../../api/accountingApi';
import { authApi } from '../../api/authApi';
import { queryKeys } from '../../api/queryKeys';
import { useCompanyModuleStates, hasCompanyBranchReadRole } from '../../api/queries';
import { garageApi } from '../../api/garageApi';
import { phase5Api, phase5Mutation, InvestorProfitLossOffsetOptions, Phase5Expense, Phase5FundCredit, Phase5InterimDueItem, Phase5InterimOverview, Phase5Investor, Phase5PrincipalReturn, Phase5Purchase, Phase5Sale, Phase5SaleCorrection, Phase5Vehicle, SalePaymentStatus, VehicleFinancialPosition } from '../../api/phase5Api';
import { ApiError } from '../../api/apiError';
import { BranchListItem, BranchSummary } from '../../api/types';
import type { CompanyModuleCode } from '../../api/types';
import { PageKpiRow, PageKpiItem } from './PageKpiRow';
import { InvestorDetailDrawer } from './InvestorDetailDrawer';
import { EntityViewToggle, EntityViewMode } from './EntityViewToggle';
import { LockedTableShell, LOCKED_TABLE_THEAD_CLASS, LOCKED_TABLE_TBODY_CLASS, ENTITY_CARD_GRID_CLASS } from './LockedTableShell';
import { VehicleImageSlot } from './VehicleImageSlot';
import { VehicleImageUploadField } from './VehicleImageUploadField';
import {
  computeInventoryTotal,
  EMPTY_INVENTORY_ATTACHMENT,
  formatInventoryRowSummary,
  InventoryAttachmentSection,
  InventoryAttachmentState,
} from './InventoryAttachmentSection';
import { useInventoryProducts } from '../../api/inventoryQueries';
import { SmartCategorySelect } from './SmartCategorySelect';
import { SupplierSelectField } from './SupplierSelectField';
import { InvestorVehicleLedgerView } from './InvestorVehicleLedgerView';

type RouteKey = 'Stock / Investor' | 'Sold Vehicles' | 'Investor Fund' | 'Investor Ledger' | 'Vehicle Sales' | 'Collections' | 'Sale Corrections & Refunds' | 'Running Capital';
type FormKind =
  | 'vehicle' | 'vehicleEdit' | 'vehicleDeactivate' | 'vehicleReassignInvestor'
  | 'purchase' | 'purchasePayment' | 'purchaseRefund' | 'purchaseCorrection' | 'purchaseReverse'
  | 'expense' | 'expensePayment' | 'expenseRefund' | 'expenseCorrection' | 'expenseReverse' | 'expenseSupplierReturn' | 'sale'
  | 'saleHandover' | 'saleReceipt' | 'saleRefund' | 'saleCorrection' | 'saleReverse' | 'investor' | 'investorEdit' | 'fundCredit' | 'fundCreditEdit' | 'fundCreditCorrection' | 'principalReturn' | 'vehicleMove' | 'profitPayment' | 'overdraftRefill' | 'capitalRecovery' | 'principalRefundReview';
type FormAction = { kind: FormKind; targetId?: string };
type FieldType = 'text' | 'money' | 'datetime' | 'select' | 'checkbox';
interface FieldOption { value: string; label: string }
interface FieldSpec { key: string; label: string; type: FieldType; required?: boolean; options?: FieldOption[]; emptyLabel?: string; help?: string; placeholder?: string }
interface FormCommand { module: 'investment' | 'vehicle-management'; suffix: string; body: Record<string, unknown>; method?: 'POST' | 'PATCH' }
interface ExpenseDraftRow {
  localId: string;
  mode: 'manual' | 'inventory';
  category_id: string;
  description: string;
  amount: string;
  supplier_id: string;
  inventory: InventoryAttachmentState;
}

function makeExpenseDraftRow(mode: 'manual' | 'inventory' = 'manual'): ExpenseDraftRow {
  return {
    localId: `exp-row-${Math.random().toString(36).slice(2, 10)}-${Date.now()}`,
    mode,
    category_id: '',
    description: '',
    amount: '',
    supplier_id: '',
    inventory: EMPTY_INVENTORY_ATTACHMENT,
  };
}

const PHASE5_ROOT = ['phase5'] as const;
const VEHICLE_MODULE = 'vehicle_management';
const INVESTMENT_MODULE = 'investment';
const ACCOUNTING_MODULE = 'accounting';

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

function displayDate(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' }).format(parsed);
}

function displayDateTime(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(parsed);
}

function isFutureDateTime(value?: string): boolean {
  if (!value) return false;
  const parsed = new Date(value);
  return !Number.isNaN(parsed.getTime()) && parsed.getTime() > Date.now();
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    const fieldMessages = Object.values(error.fieldErrors).flat().filter(Boolean);
    if (fieldMessages.length > 0) {
      return fieldMessages.join(' ');
    }
    return error.message;
  }
  return error instanceof Error ? error.message : 'The request could not be completed. Try again.';
}

function isCompanyAccountant(company: { company_wide_roles?: string[] } | null): boolean {
  return Boolean(company?.company_wide_roles?.includes('accountant'));
}

function moneyCents(value: string): bigint {
  const normalized = value.trim().replace(/,/g, '');
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(normalized);
  if (!match) throw new Error('Enter a valid amount with up to two decimal places.');
  return BigInt(match[1]) * 100n + BigInt((match[2] ?? '').padEnd(2, '0'));
}

function moneyFromCents(value: bigint): string {
  if (value < 0n) throw new Error('The amount cannot be negative.');
  return `${value / 100n}.${String(value % 100n).padStart(2, '0')}`;
}

function isPositiveMoney(value: string): boolean {
  try { return moneyCents(value) > 0n; } catch { return false; }
}

function validatePurchaseFundingInputs(
  purchaseCostRaw: string,
  investorFundRaw: string,
  investorId: string,
  checkInvestor: boolean,
): { cost: string; fund: string; investorId: string | null } {
  const costCents = moneyCents(purchaseCostRaw);
  if (costCents <= 0n) throw new Error('Purchase cost must be greater than zero.');
  const cost = moneyFromCents(costCents);
  if (!checkInvestor) {
    return { cost, fund: '0.00', investorId: null };
  }
  const fundCents = moneyCents(investorFundRaw || '0.00');
  if (fundCents > costCents) {
    throw new Error('Investor Fund allocation cannot exceed the Purchase cost.');
  }
  const cleanInvestorId = investorId.trim();
  if (fundCents === 0n && cleanInvestorId) {
    throw new Error('Enter an Investor Fund allocation greater than 0.00, or clear the Investor selection.');
  }
  if (fundCents > 0n && !cleanInvestorId) {
    throw new Error('Select an Investor when Investor Fund allocation is greater than 0.00.');
  }
  return {
    cost,
    fund: moneyFromCents(fundCents),
    investorId: fundCents > 0n ? cleanInvestorId : null,
  };
}

function PageControls({ page, hasPrevious, hasNext, onChange }: { page: number; hasPrevious: boolean; hasNext: boolean; onChange: (page: number) => void }) {
  if (!hasPrevious && !hasNext) return null;
  return (
    <div className="mt-3 flex items-center justify-end gap-2 text-xs">
      <button type="button" disabled={!hasPrevious} onClick={() => onChange(Math.max(1, page - 1))} className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] px-2.5 font-semibold disabled:opacity-40 dark:border-zinc-700">
        <ChevronLeft className="h-3.5 w-3.5" /> Previous
      </button>
      <span className="min-w-14 text-center text-gray-500">Page {page}</span>
      <button type="button" disabled={!hasNext} onClick={() => onChange(page + 1)} className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] px-2.5 font-semibold disabled:opacity-40 dark:border-zinc-700">
        Next <ChevronRight className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

type ConfirmedLossAllocation = {
  investor_loss_amount?: string;
  company_loss_amount?: string;
  use_suggested_split?: boolean;
  allow_open_seller_payable?: boolean;
};

function salePaymentStatusForSale(sale: Phase5Sale): SalePaymentStatus {
  if (moneyCents(sale.refund_payable) > 0n) return 'REFUND_PENDING';
  if (moneyCents(sale.receivable) <= 0n) return 'PAID';
  if (moneyCents(sale.net_received) > 0n) return 'PARTIAL';
  return 'UNPAID';
}

function SalePaymentBadge({ status }: { status?: SalePaymentStatus | null }) {
  if (!status) return null;
  const cfg: Record<SalePaymentStatus, { label: string; cls: string }> = {
    PAID: { label: 'Fully Paid', cls: 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300' },
    PARTIAL: { label: 'Partially Paid', cls: 'border border-orange-200 bg-orange-50 text-orange-700 dark:border-orange-900 dark:bg-orange-950/40 dark:text-orange-300' },
    UNPAID: { label: 'Unpaid', cls: 'border border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300' },
    REFUND_PENDING: { label: 'Refund Pending', cls: 'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300' },
  };
  const style = cfg[status];
  return <span className={`inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-[9px] font-bold ${style.cls}`}>{style.label}</span>;
}

function HandoverStatusBadge({ isHandedOver, handoverAt }: { isHandedOver?: boolean; handoverAt?: string | null }) {
  if (isHandedOver === false) {
    return (
      <span className="inline-flex shrink-0 items-center rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[9px] font-bold text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
        Not Handed Over
      </span>
    );
  }
  return (
    <span className="inline-flex shrink-0 items-center rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[9px] font-bold text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
      Handed Over{handoverAt ? ` · ${displayDate(handoverAt)}` : ''}
    </span>
  );
}

function VehicleFinancialPositionCard({ position, canConfirm, isConfirming, confirmError, onConfirm, canPayInvestorProfit, onPayInvestorProfit, investorOverdraftAmount, onApplyProfitToOverdraft, canCreateInvestorLossOffset, lossOffsetOptions, lossOffsetOptionsLoading, lossOffsetOptionsError, creatingInvestorLossOffset, investorLossOffsetError, onCreateInvestorLossOffset, canEndResponsibility, endingResponsibility, endResponsibilityError, onEndResponsibility, onPaySellerDue, highlightResultConfirm, onClearHighlight }: {
  position: VehicleFinancialPosition;
  canConfirm: boolean;
  isConfirming: boolean;
  confirmError: string | null;
  onConfirm: (reason: string, loss?: ConfirmedLossAllocation) => void;
  canPayInvestorProfit: boolean;
  onPayInvestorProfit: (resultConfirmationId: string) => void;
  investorOverdraftAmount?: string | null;
  onApplyProfitToOverdraft?: (resultConfirmationId: string, suggestedMax: string) => void;
  canCreateInvestorLossOffset: boolean;
  lossOffsetOptions: InvestorProfitLossOffsetOptions | null;
  lossOffsetOptionsLoading: boolean;
  lossOffsetOptionsError: string | null;
  creatingInvestorLossOffset: boolean;
  investorLossOffsetError: string | null;
  onCreateInvestorLossOffset: (lossResultId: string, profitResultId: string, amount: string, reason: string) => Promise<unknown>;
  canEndResponsibility?: boolean;
  endingResponsibility?: boolean;
  endResponsibilityError?: string | null;
  onEndResponsibility?: (reason: string) => Promise<unknown>;
  onPaySellerDue?: () => void;
  highlightResultConfirm?: boolean;
  onClearHighlight?: () => void;
}) {
  const confirmBtnRef = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (highlightResultConfirm && confirmBtnRef.current) {
      confirmBtnRef.current.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
      confirmBtnRef.current.focus?.({ preventScroll: true });
    }
  }, [highlightResultConfirm]);
  const profitPaymentReady = Boolean(
    position.capital_recovery?.is_complete
      && position.confirmed_result?.is_current
      && position.status === 'READY_FOR_REVIEW'
      && moneyCents(position.buyer_receivable ?? '0.00') === 0n
      && moneyCents(position.buyer_refund_payable ?? '0.00') === 0n,
  );
  const [reason, setReason] = useState('Verified and confirmed');
  const [investorLoss, setInvestorLoss] = useState('');
  const [companyLoss, setCompanyLoss] = useState('');
  const [allowOpenSellerPayable, setAllowOpenSellerPayable] = useState(false);
  useEffect(() => {
    setInvestorLoss(position.suggested_loss_split?.investor_loss ?? '');
    setCompanyLoss(position.suggested_loss_split?.company_loss ?? '');
    setAllowOpenSellerPayable(false);
  }, [position.source_version, position.suggested_loss_split?.investor_loss, position.suggested_loss_split?.company_loss]);
  const lossAllocationValid = (() => {
    if (position.status !== 'LOSS_REVIEW_REQUIRED') return true;
    try {
      const investor = moneyCents(investorLoss);
      const company = moneyCents(companyLoss);
      const result = position.calculated_result;
      return Boolean(result?.startsWith('-') && investor + company === moneyCents(result.slice(1)) && (position.investor_id || investor === 0n));
    } catch { return false; }
  })();
  const [offsetOpen, setOffsetOpen] = useState(false);
  const [offsetResultId, setOffsetResultId] = useState('');
  const [offsetAmount, setOffsetAmount] = useState('');
  const [offsetReason, setOffsetReason] = useState('');
  const [endRespOpen, setEndRespOpen] = useState(false);
  const [endRespReason, setEndRespReason] = useState('');
  useEffect(() => {
    const options = lossOffsetOptions?.target_options ?? [];
    if (!options.length) {
      setOffsetResultId('');
      return;
    }
    if (!options.some((option) => option.result_id === offsetResultId)) {
      setOffsetResultId(options[0].result_id);
      setOffsetAmount('');
    }
  }, [lossOffsetOptions, offsetResultId]);
  const selectedOffsetTarget = lossOffsetOptions?.target_options.find((option) => option.result_id === offsetResultId) ?? null;
  const offsetMaximum = (() => {
    if (!lossOffsetOptions || !selectedOffsetTarget) return null;
    const lossCents = moneyCents(lossOffsetOptions.loss_remaining_amount);
    const profitCents = moneyCents(selectedOffsetTarget.remaining_amount);
    return moneyFromCents(lossCents < profitCents ? lossCents : profitCents);
  })();
  const offsetAmountValid = (() => {
    if (!offsetMaximum) return false;
    try {
      const amount = moneyCents(offsetAmount);
      return amount > 0n && amount <= moneyCents(offsetMaximum);
    } catch {
      return false;
    }
  })();
  const submitLossOffset = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const lossResultId = position.confirmed_result?.id;
    if (!lossResultId || !selectedOffsetTarget || !offsetAmountValid || offsetReason.trim().length < 3) return;
    try {
      const normalizedAmount = moneyFromCents(moneyCents(offsetAmount));
      await onCreateInvestorLossOffset(lossResultId, selectedOffsetTarget.result_id, normalizedAmount, offsetReason.trim());
      setOffsetOpen(false);
      setOffsetAmount('');
      setOffsetReason('');
    } catch {
      // Keep the entered values available for a safe retry; the error is rendered below.
    }
  };
  const status = {
    NOT_PURCHASED: 'Purchase not recorded',
    NOT_SOLD: 'Not sold',
    PROVISIONAL_COLLECTION: 'Collection in progress',
    REFUND_PENDING: 'Buyer refund pending',
    LOSS_REVIEW_REQUIRED: 'Loss needs review',
    READY_FOR_REVIEW: 'Ready for Accountant review',
  }[position.status];
  const resultNum = position.calculated_result !== null ? Number(position.calculated_result) : null;
  return (
    <section aria-label="Vehicle financial position" className="rounded-lg border border-[#e5ddd4] bg-[#faf8f6] p-2.5 dark:border-zinc-700 dark:bg-zinc-950">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Current vehicle position</h3>
        <span className="rounded-full border border-[#e2d8ce] bg-white px-2.5 py-0.5 text-[10px] font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-300">{status}</span>
      </div>

      {/* Primary Summary Strip */}
      <div className="mt-1.5 grid grid-cols-1 gap-1.5 sm:grid-cols-3">
        <div className="rounded-md border border-[#ede7e1] bg-white px-2.5 py-1 dark:border-zinc-800 dark:bg-zinc-900">
          <div className="text-[10px] font-bold uppercase tracking-wider text-gray-500">Total cost</div>
          <div className="text-sm font-extrabold tabular-nums text-gray-950 dark:text-white">{formatMoney(position.total_vehicle_cost)}</div>
        </div>
        <div className="rounded-md border border-[#ede7e1] bg-white px-2.5 py-1 dark:border-zinc-800 dark:bg-zinc-900">
          <div className="text-[10px] font-bold uppercase tracking-wider text-gray-500">Sale price</div>
          <div className="text-sm font-extrabold tabular-nums text-gray-950 dark:text-white">
            {position.sale_price !== null ? formatMoney(position.sale_price) : 'Not sold'}
          </div>
        </div>
        <div className="rounded-md border border-[#ede7e1] bg-white px-2.5 py-1 dark:border-zinc-800 dark:bg-zinc-900">
          <div className="flex items-center justify-between gap-1 text-[10px] font-bold uppercase tracking-wider text-gray-500">
            <span>Calculated result</span>
            {resultNum !== null && Number.isFinite(resultNum) && (
              <span className={`rounded-full px-1.5 py-0.5 text-[9px] font-extrabold ${
                resultNum > 0
                  ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300'
                  : resultNum < 0
                    ? 'bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300'
                    : 'bg-gray-100 text-gray-600 dark:bg-zinc-800 dark:text-gray-300'
              }`}>
                {resultNum > 0 ? 'Profit' : resultNum < 0 ? 'Loss' : 'Break-even'}
              </span>
            )}
          </div>
          <div className={`text-sm font-extrabold tabular-nums ${
            resultNum !== null && resultNum < 0
              ? 'text-red-700 dark:text-red-400'
              : resultNum !== null && resultNum > 0
                ? 'text-emerald-700 dark:text-emerald-400'
                : 'text-gray-950 dark:text-white'
          }`}>
            {position.calculated_result !== null ? formatMoney(position.calculated_result) : '—'}
          </div>
        </div>
      </div>

      {/* Supporting Breakdown */}
      <div className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1.5 border-t border-[#efe7df] pt-2 text-[11px] tabular-nums dark:border-zinc-800 sm:grid-cols-3 lg:grid-cols-6">
        <div><span className="text-gray-500">Purchase cost</span><div className="font-semibold">{formatMoney(position.purchase_cost)}</div></div>
        <div><span className="text-gray-500">Vehicle expenses</span><div className="font-semibold">{formatMoney(position.vehicle_expense_cost)}</div></div>
        <div><span className="text-gray-500">Net collected</span><div className="font-semibold">{formatMoney(position.actual_net_collection)}</div></div>
        <div><span className="text-gray-500">Investor Fund</span><div className="font-semibold">{formatMoney(position.investor_fund_cost)}</div></div>
        <div><span className="text-gray-500">Running Capital</span><div className="font-semibold">{formatMoney(position.running_capital_cost)}</div></div>
        {position.post_settlement_company_cost && moneyCents(position.post_settlement_company_cost) > 0n && (
          <div><span className="text-gray-500">Post-Settlement Co.</span><div className="font-semibold">{formatMoney(position.post_settlement_company_cost)}</div></div>
        )}
        {position.unfunded_purchase_cost && moneyCents(position.unfunded_purchase_cost) > 0n && (
          <div><span className="text-amber-700 dark:text-amber-300">Unfunded Seller Due</span><div className="font-semibold text-amber-800 dark:text-amber-200">{formatMoney(position.unfunded_purchase_cost)}</div></div>
        )}
        {position.investor_share_percentage_snapshot !== null && <div><span className="text-gray-500">Investor share at Purchase</span><div className="font-semibold">{position.investor_share_percentage_snapshot}%</div></div>}
        {position.sale_price !== null && <div><span className="text-gray-500">Buyer receivable</span><div className="font-semibold">{formatMoney(position.buyer_receivable)}</div></div>}
        {position.sale_price !== null && <div><span className="text-gray-500">Refund payable</span><div className="font-semibold">{formatMoney(position.buyer_refund_payable)}</div></div>}
        {position.capital_recovery && position.sale_price !== null && (
          <div>
            <span className="text-gray-500">Capital recovery</span>
            <div className="font-semibold">
              {formatMoney(position.capital_recovery.investor_principal)} inv · {formatMoney(position.capital_recovery.running_capital)} rc
              {position.capital_recovery.principal_refund_debited && moneyCents(position.capital_recovery.principal_refund_debited) > 0n && (
                <span className="ml-1 text-[10px] text-rose-700 dark:text-rose-300">
                  (−{formatMoney(position.capital_recovery.principal_refund_debited)} refund debit → net {formatMoney(position.capital_recovery.net_investor_principal ?? position.capital_recovery.investor_principal)})
                </span>
              )}
              {' '}
              <span className={`ml-1 rounded-full px-1.5 py-0.5 text-[9px] font-bold ${position.capital_recovery.is_complete ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-200'}`}>
                {position.capital_recovery.is_complete ? 'Complete' : 'Pending'}
              </span>
            </div>
          </div>
        )}
      </div>
      {position.unfunded_purchase_cost && moneyCents(position.unfunded_purchase_cost) > 0n && (
        onPaySellerDue ? (
          <button
            type="button"
            role="status"
            onClick={onPaySellerDue}
            className="mt-2 flex w-full items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-left text-[11px] font-bold text-amber-900 hover:bg-amber-100 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200 dark:hover:bg-amber-950/50 cursor-pointer"
          >
            <span>Seller Due: {formatMoney(position.unfunded_purchase_cost)} unfunded. Settle before confirming result.</span>
            <span className="shrink-0 rounded bg-amber-200/80 px-2 py-0.5 text-[10px] font-extrabold text-amber-950 dark:bg-amber-900/60 dark:text-amber-100">
              Pay / Fund Due →
            </span>
          </button>
        ) : (
          <p role="status" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
            Seller Due: {formatMoney(position.unfunded_purchase_cost)} unfunded. Settle before confirming result.
          </p>
        )
      )}
      {position.profit_share_status === 'AGREEMENT_SNAPSHOT_MISSING' && (
        <p role="status" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
          No matching Investor share agreement snapshot is available for this Vehicle. The Investor share cannot be derived from later terms; review the historical agreement before reconciliation.
        </p>
      )}
      {position.suggested_loss_split && !position.confirmed_result?.is_current && <p role="status" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">Suggested Loss for review: Investor {formatMoney(position.suggested_loss_split.investor_loss)} · Company {formatMoney(position.suggested_loss_split.company_loss)}. Based on the saved agreement where available; amounts can be edited. This is a calculation, not a confirmed Loss or Fund deduction.</p>}
      {position.confirmed_result && <div className={`mt-2 rounded-lg px-3 py-2 text-[11px] ${position.confirmed_result.is_current ? 'bg-emerald-50 text-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200' : 'bg-amber-50 text-amber-900 dark:bg-amber-950/30 dark:text-amber-200'}`}>
        <p>{position.confirmed_result.is_current ? 'Accountant-confirmed result' : 'Source records changed after confirmation; a new review is required'} · Investor {formatMoney(position.confirmed_result.investor_share_amount)} · Company {formatMoney(position.confirmed_result.company_share_amount)}</p>
        {position.confirmed_result.result_kind === 'LOSS' && position.confirmed_result.suggested_investor_loss != null && position.confirmed_result.suggested_company_loss != null && <p className="mt-1">Original suggestion: Investor {formatMoney(position.confirmed_result.suggested_investor_loss)} · Company {formatMoney(position.confirmed_result.suggested_company_loss)}</p>}
        {position.investor_id && position.confirmed_result.result_kind === 'PROFIT' && <p className="mt-1">Actual Investor Profit paid {formatMoney(position.confirmed_result.investor_profit_paid)}{position.confirmed_result.investor_loss_offset_applied && moneyCents(position.confirmed_result.investor_loss_offset_applied) > 0n ? ` · Loss offset applied ${formatMoney(position.confirmed_result.investor_loss_offset_applied)}` : ''}{position.confirmed_result.investor_overdraft_refill_applied && moneyCents(position.confirmed_result.investor_overdraft_refill_applied) > 0n ? ` · Overdraft refill applied ${formatMoney(position.confirmed_result.investor_overdraft_refill_applied)}` : ''} · Remaining share {formatMoney(position.confirmed_result.investor_profit_remaining)}</p>}
        {position.confirmed_result.result_kind === 'LOSS' && position.confirmed_result.investor_loss_offset_applied && moneyCents(position.confirmed_result.investor_loss_offset_applied) > 0n && (
          <p className="mt-1">Loss offset applied to Profit: {formatMoney(position.confirmed_result.investor_loss_offset_applied)}</p>
        )}
        {position.confirmed_result.investor_future_adjustment_applied && moneyCents(position.confirmed_result.investor_future_adjustment_applied) > 0n &&
          <p className="mt-1">Applied to earlier Investor recoverable {formatMoney(position.confirmed_result.investor_future_adjustment_applied)}</p>}
        {moneyCents(position.confirmed_result.investor_profit_overpaid) > 0n && <p role="status" className="mt-1 font-semibold text-amber-800 dark:text-amber-200">Paid exceeds the current confirmed share by {formatMoney(position.confirmed_result.investor_profit_overpaid)}. Review recovery manually; no automatic Fund deduction is made.</p>}
        {canPayInvestorProfit && position.confirmed_result.result_kind === 'PROFIT' && moneyCents(position.confirmed_result.investor_profit_remaining) > 0n && (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {investorOverdraftAmount && moneyCents(investorOverdraftAmount) > 0n && onApplyProfitToOverdraft && (
              <button
                type="button"
                disabled={!profitPaymentReady}
                onClick={() => {
                  const overdraftCents = moneyCents(investorOverdraftAmount);
                  const remainCents = moneyCents(position.confirmed_result!.investor_profit_remaining);
                  const suggested = moneyFromCents(overdraftCents < remainCents ? overdraftCents : remainCents);
                  onApplyProfitToOverdraft(position.confirmed_result!.id, suggested);
                }}
                className="h-8 rounded-lg bg-amber-600 px-3 text-[10px] font-bold text-white hover:bg-amber-700 disabled:opacity-50 cursor-pointer"
              >
                Apply Profit to Overdraft ({formatMoney(investorOverdraftAmount)})
              </button>
            )}
            <button type="button" disabled={!profitPaymentReady} onClick={() => onPayInvestorProfit(position.confirmed_result!.id)} className="h-8 rounded-lg bg-[#18181b] px-3 text-[10px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer">Record Investor Profit payment</button>
            <p className="w-full mt-0.5">{profitPaymentReady ? (investorOverdraftAmount && moneyCents(investorOverdraftAmount) > 0n ? 'Company Capital overdraft must be refilled first using Apply Profit to Overdraft before cash payout.' : 'Current source-linked recovery and Buyer balances are resolved.') : 'Payment requires current source-linked Investor/Company recovery, a current result, and resolved Buyer balances.'}</p>
          </div>
        )}
        {canCreateInvestorLossOffset && position.confirmed_result.result_kind === 'LOSS' && <button type="button" onClick={() => setOffsetOpen((open) => !open)} className="mt-2 ml-1 h-8 rounded-lg border border-[#e2d8ce] px-3 text-[10px] font-bold dark:border-zinc-700">{offsetOpen ? 'Close Loss offset' : 'Apply Loss to available Profit'}</button>}
      </div>}
      {offsetOpen && canCreateInvestorLossOffset && lossOffsetOptions && <form onSubmit={submitLossOffset} className="mt-2 grid gap-2 rounded-lg border border-[#e2d8ce] bg-white p-2.5 dark:border-zinc-700 dark:bg-zinc-900 sm:grid-cols-2">
        <p className="sm:col-span-2 text-[10px] text-gray-600 dark:text-gray-300">Remaining confirmed Loss: <strong>{formatMoney(lossOffsetOptions.loss_remaining_amount)}</strong>. This adjusts unpaid Vehicle Profit. It does not reduce Fund or move Cash/Bank money.</p>
        <label className="min-w-0 text-[10px] font-bold text-gray-600 dark:text-gray-300">Available Vehicle Profit
          <select value={offsetResultId} onChange={(event) => { setOffsetResultId(event.target.value); setOffsetAmount(''); }} required className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950">
            {lossOffsetOptions.target_options.map((target) => <option key={target.result_id} value={target.result_id}>{target.registration} · {displayDate(target.sale_date)} · available {formatMoney(target.remaining_amount)}</option>)}
          </select>
        </label>
        <label className="min-w-0 text-[10px] font-bold text-gray-600 dark:text-gray-300">Offset amount
          <input type="number" min="0.01" step="0.01" max={offsetMaximum ?? undefined} inputMode="decimal" value={offsetAmount} onChange={(event) => setOffsetAmount(event.target.value)} required className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950" />
        </label>
        <label className="min-w-0 text-[10px] font-bold text-gray-600 dark:text-gray-300 sm:col-span-2">Reason
          <input value={offsetReason} onChange={(event) => setOffsetReason(event.target.value)} minLength={3} maxLength={500} required className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950" placeholder="Explain this Loss adjustment" />
        </label>
        <div className="sm:col-span-2 flex flex-wrap items-center justify-end gap-2">
          <button type="submit" disabled={creatingInvestorLossOffset || !selectedOffsetTarget || !offsetAmountValid || offsetReason.trim().length < 3} className="h-8 rounded-lg bg-[#18181b] px-3 text-[10px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black">{creatingInvestorLossOffset ? 'Saving…' : 'Save Loss offset'}</button>
        </div>
      </form>}
      {offsetOpen && lossOffsetOptionsLoading && <p role="status" className="mt-2 text-[11px] text-gray-500">Loading later confirmed Vehicle Profit…</p>}
      {offsetOpen && lossOffsetOptionsError && <p role="alert" className="mt-2 text-[11px] text-red-700 dark:text-red-300">{lossOffsetOptionsError}</p>}
      {offsetOpen && lossOffsetOptions && lossOffsetOptions.target_options.length === 0 && <p role="status" className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-[11px] text-amber-900 dark:bg-amber-950/30 dark:text-amber-200">No current Profit remains available to offset this Loss.</p>}
      {offsetOpen && investorLossOffsetError && <p role="alert" className="mt-2 text-[11px] text-red-700 dark:text-red-300">{investorLossOffsetError}</p>}
      {canConfirm && (!position.unfunded_purchase_cost || moneyCents(position.unfunded_purchase_cost) === 0n || allowOpenSellerPayable) && position.profit_share_status !== 'AGREEMENT_SNAPSHOT_MISSING' && ['READY_FOR_REVIEW', 'LOSS_REVIEW_REQUIRED'].includes(position.status) && !position.confirmed_result?.is_current && (
        <div className="mt-2 flex flex-col gap-2 rounded-lg border border-[#e2d8ce] bg-white p-2.5 dark:border-zinc-700 dark:bg-zinc-900 sm:flex-row sm:items-end">
          <label className="min-w-0 flex-1 text-[10px] font-bold text-gray-600 dark:text-gray-300">Accountant review note <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={500} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950" placeholder="Explain the result or Loss confirmation" /></label>
          {position.status === 'LOSS_REVIEW_REQUIRED' && <><label className="min-w-28 text-[10px] font-bold text-gray-600 dark:text-gray-300">Investor Loss<input aria-label="Investor Loss amount" type="number" min="0" step="0.01" inputMode="decimal" disabled={!position.investor_id} value={investorLoss} onChange={(event) => setInvestorLoss(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 px-2 text-xs disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-950" /></label><label className="min-w-28 text-[10px] font-bold text-gray-600 dark:text-gray-300">Company Loss<input aria-label="Company Loss amount" type="number" min="0" step="0.01" inputMode="decimal" value={companyLoss} onChange={(event) => setCompanyLoss(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950" /></label></>}
          {position.status === 'LOSS_REVIEW_REQUIRED' && position.suggested_loss_split && (
            <button
              type="button"
              onClick={() => {
                setInvestorLoss(position.suggested_loss_split!.investor_loss);
                setCompanyLoss(position.suggested_loss_split!.company_loss);
              }}
              className="h-9 shrink-0 rounded-lg border border-[#e2d8ce] px-2.5 text-[10px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 cursor-pointer"
            >
              Use suggested split
            </button>
          )}
          <button
            ref={confirmBtnRef}
            type="button"
            data-highlighted-action={highlightResultConfirm ? 'true' : undefined}
            disabled={isConfirming || reason.trim().length < 3 || !lossAllocationValid}
            onClick={() => {
              if (highlightResultConfirm) onClearHighlight?.();
              onConfirm(
                reason.trim(),
                position.status === 'LOSS_REVIEW_REQUIRED'
                  ? {
                      investor_loss_amount: moneyFromCents(moneyCents(investorLoss)),
                      company_loss_amount: moneyFromCents(moneyCents(companyLoss)),
                      ...(allowOpenSellerPayable ? { allow_open_seller_payable: true } : {}),
                    }
                  : (allowOpenSellerPayable ? { allow_open_seller_payable: true } : undefined),
              );
            }}
            className={
              highlightResultConfirm
                ? 'inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg border-2 border-red-600 bg-red-600 px-3 text-xs font-extrabold text-white shadow-lg shadow-red-500/30 ring-4 ring-red-400/75 hover:bg-red-700 disabled:opacity-50 cursor-pointer'
                : 'h-9 shrink-0 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer'
            }
          >
            {highlightResultConfirm && (
              <span className="h-2 w-2 rounded-full bg-white animate-ping motion-reduce:animate-none" aria-hidden="true" />
            )}
            <span>{isConfirming ? 'Confirming…' : position.status === 'LOSS_REVIEW_REQUIRED' ? 'Confirm reviewed Loss' : 'Confirm result'}</span>
          </button>
        </div>
      )}
      {canConfirm && position.unfunded_purchase_cost && moneyCents(position.unfunded_purchase_cost) > 0n && !position.confirmed_result?.is_current && (
        <label className="mt-2 inline-flex items-center gap-2 text-[11px] font-bold text-amber-800 dark:text-amber-200 cursor-pointer">
          <input
            type="checkbox"
            checked={allowOpenSellerPayable}
            onChange={(event) => setAllowOpenSellerPayable(event.target.checked)}
            className="h-3.5 w-3.5 rounded border-amber-400 accent-amber-600"
          />
          <span>Override open Seller Due warning and confirm Vehicle result anyway</span>
        </label>
      )}
      {position.status === 'LOSS_REVIEW_REQUIRED' && !lossAllocationValid && <p role="status" className="mt-1 text-[11px] text-amber-700 dark:text-amber-300">Investor and Company Loss amounts must add up to the Vehicle Loss.</p>}
      {confirmError && <p role="alert" className="mt-2 text-[11px] text-red-700 dark:text-red-300">{confirmError}</p>}
      {position.investor_responsibility && position.investor_responsibility.status !== 'NONE' && (
        <div className="mt-1.5 rounded-lg border border-[#e2d8ce] bg-white px-2.5 py-1.5 text-[11px] dark:border-zinc-700 dark:bg-zinc-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-bold text-gray-700 dark:text-gray-200">Investor responsibility</span>
              <span className={`rounded-full px-2 py-0.5 text-[9px] font-extrabold uppercase ${
                position.investor_responsibility.status === 'ENDED'
                  ? 'border border-gray-300 bg-gray-100 text-gray-700 dark:border-zinc-600 dark:bg-zinc-800 dark:text-gray-300'
                  : 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300'
              }`}>
                {position.investor_responsibility.status}
              </span>
              {position.investor_responsibility.investor_name && <span className="text-gray-500">· {position.investor_responsibility.investor_name}</span>}
            </div>
            {position.investor_responsibility.status === 'ACTIVE' && canEndResponsibility && position.settlement_eligible && onEndResponsibility && (
              <button
                type="button"
                onClick={() => setEndRespOpen((open) => !open)}
                className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer"
              >
                {endRespOpen ? 'Cancel' : 'End Investor responsibility'}
              </button>
            )}
          </div>
          {position.investor_responsibility.status === 'ENDED' && (
            <p className="mt-1 text-[10px] text-gray-500">
              Ended {position.investor_responsibility.ended_at ? displayDate(position.investor_responsibility.ended_at) : ''}
              {position.investor_responsibility.end_reason ? ` · ${position.investor_responsibility.end_reason}` : ''}
            </p>
          )}
          {endRespOpen && position.investor_responsibility.status === 'ACTIVE' && onEndResponsibility && (
            <form
              className="mt-2 flex flex-col gap-2 sm:flex-row sm:items-end"
              onSubmit={async (event) => {
                event.preventDefault();
                if (endRespReason.trim().length < 3 || endingResponsibility) return;
                try {
                  await onEndResponsibility(endRespReason.trim());
                  setEndRespOpen(false);
                  setEndRespReason('');
                } catch {
                  // error rendered below
                }
              }}
            >
              <label className="min-w-0 flex-1 text-[10px] font-bold text-gray-600 dark:text-gray-300">
                Reason to end Investor responsibility
                <input
                  value={endRespReason}
                  onChange={(event) => setEndRespReason(event.target.value)}
                  minLength={3}
                  maxLength={500}
                  required
                  placeholder="Vehicle sold and obligations settled"
                  className="mt-1 h-8 w-full rounded-lg border border-gray-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                />
              </label>
              <button
                type="submit"
                disabled={endingResponsibility || endRespReason.trim().length < 3}
                className="h-8 shrink-0 rounded-lg bg-[#18181b] px-3 text-[10px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black"
              >
                {endingResponsibility ? 'Ending…' : 'Confirm end'}
              </button>
            </form>
          )}
          {endResponsibilityError && <p role="alert" className="mt-1 text-[11px] text-red-700 dark:text-red-300">{endResponsibilityError}</p>}
        </div>
      )}
      <p className="mt-1.5 text-[10px] text-gray-500">Calculation uses current source records. Confirmation records Investor/Company shares; it does not post cash or mark any amount Paid.</p>
    </section>
  );
}

export const Phase5WorkspaceView: React.FC<{
  routeKey: RouteKey;
  initialVehicleId?: string | null;
  highlightAction?: 'capital_recovery' | 'result_confirmation' | 'refund_review' | null;
  onClearHighlightAction?: () => void;
  openRegistration?: boolean;
  onRegistrationClose?: () => void;
  onSelectRoute?: (routeKey: string) => void;
  onOpenVehicleWorkspace?: (vehicleId: string) => void;
}> = ({ routeKey, initialVehicleId = null, highlightAction = null, onClearHighlightAction, openRegistration = false, onRegistrationClose, onSelectRoute, onOpenVehicleWorkspace }) => {
  const { status, user, currentCompany } = useAuth();
  const canPresentWriteActions = useCanPresentBusinessWriteActions();
  const queryClient = useQueryClient();
  const moduleQuery = useCompanyModuleStates();
  const canRead = status === 'authenticated' && Boolean(currentCompany) && hasCompanyBranchReadRole(user);
  const companyAccountant = isCompanyAccountant(currentCompany);
  const [branchId, setBranchId] = useState('');
  const [page, setPage] = useState(1);
  const [returnsPage, setReturnsPage] = useState(1);
  const [detailPage, setDetailPage] = useState(1);
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [selectedVehicleId, setSelectedVehicleId] = useState<string | null>(initialVehicleId);
  const [workersVehicle, setWorkersVehicle] = useState<Phase5Vehicle | null>(null);
  const [investorFilterId, setInvestorFilterId] = useState('');
  const [hasWorkersOnly, setHasWorkersOnly] = useState(false);
  const [workerDate, setWorkerDate] = useState(() => istDateString());
  const [formAction, setFormAction] = useState<FormAction | null>(null);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [expenseInventory, setExpenseInventory] = useState<InventoryAttachmentState>(
    EMPTY_INVENTORY_ATTACHMENT,
  );
  const [expenseDraftRows, setExpenseDraftRows] = useState<ExpenseDraftRow[]>(() => [makeExpenseDraftRow('manual')]);
  const [message, setMessage] = useState<string | null>(null);
  const [vehicleImageFile, setVehicleImageFile] = useState<File | null>(null);
  const [removeVehicleImage, setRemoveVehicleImage] = useState(false);
  const [soldEditWarning, setSoldEditWarning] = useState<{ kind: FormKind; targetId?: string } | null>(null);
  const [soldCountdown, setSoldCountdown] = useState(5);
  const [includeReversedSales, setIncludeReversedSales] = useState(false);
  const [sellerReceiptOpen, setSellerReceiptOpen] = useState(false);
  const expenseModeTouchedRef = useRef(false);
  const lastAddedExpenseRowIdRef = useRef<string | null>(null);
  const appendExpenseRow = (mode: 'manual' | 'inventory') => {
    const nextRow = makeExpenseDraftRow(mode);
    lastAddedExpenseRowIdRef.current = nextRow.localId;
    setExpenseDraftRows((prev) => (prev.length >= 50 ? prev : [...prev, nextRow]));
  };
  const committedVehiclePatchRef = useRef<{ vehicleId: string; registration: string; model: string; expectedSellingPrice: string | null } | null>(null);
  const prevRouteKeyRef = useRef<RouteKey>(routeKey);
  const handledOpenRegRef = useRef(false);

  useEffect(() => {
    if (!soldEditWarning) return;
    setSoldCountdown(5);
    const timer = window.setInterval(() => {
      setSoldCountdown((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [soldEditWarning]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  const isFundRoute = routeKey === 'Investor Fund';
  const isLedgerRoute = routeKey === 'Investor Ledger';
  const isVehicleRoute = routeKey === 'Stock / Investor' || routeKey === 'Sold Vehicles' || routeKey === 'Running Capital';
  const isSalesRoute = routeKey === 'Vehicle Sales' || routeKey === 'Collections' || routeKey === 'Sale Corrections & Refunds';
  const needsVehicleList = isVehicleRoute;
  const states = new Map((moduleQuery.data?.modules ?? []).map((row) => [row.code, row.state]));
  const moduleOn = (code: CompanyModuleCode) => states.get(code) === 'enabled';
  const investmentOn = moduleOn(INVESTMENT_MODULE);

  const branchQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.branches(user.id, currentCompany.id) : ['companies', 'unavailable', ...PHASE5_ROOT, 'branches'],
    queryFn: async ({ signal }) => {
      if (!currentCompany) throw new Error('A single authorized Company is required.');
      const result: BranchListItem[] = [];
      let pageNumber = 1;
      let pageResult = await authApi.phase5Branches(currentCompany.id, pageNumber, signal);
      result.push(...pageResult.results);
      while (pageResult.next) {
        pageNumber += 1;
        pageResult = await authApi.phase5Branches(currentCompany.id, pageNumber, signal);
        result.push(...pageResult.results);
      }
      return result;
    },
    enabled: canRead && (companyAccountant || Boolean(currentCompany?.branches_truncated)),
    retry: false,
  });
  const branches = useMemo<Array<BranchSummary | BranchListItem>>(
    () => {
      const raw = companyAccountant || currentCompany?.branches_truncated
        ? branchQuery.data
        : currentCompany?.branches;
      if (Array.isArray(raw)) return raw;
      if (raw && typeof raw === 'object' && Array.isArray((raw as { results?: unknown }).results)) {
        return (raw as { results: Array<BranchSummary | BranchListItem> }).results;
      }
      return [];
    },
    [branchQuery.data, companyAccountant, currentCompany?.branches, currentCompany?.branches_truncated],
  );
  const branchOptions: FieldOption[] = branches.map((branch) => ({ value: branch.id, label: branch.name }));
  const purchaseNeedsAccount = (formAction?.kind === 'purchase' || formAction?.kind === 'vehicle') && isPositiveMoney(formValues.initial_payment_amount || '0.00');
  const saleNeedsAccount = formAction?.kind === 'sale' && isPositiveMoney(formValues.initial_receipt_amount || '0.00');
  const needsCashAccount = Boolean(formAction && (
    ['vehicle', 'purchasePayment', 'purchaseRefund', 'expense', 'expensePayment', 'expenseRefund', 'saleReceipt', 'saleRefund', 'saleReverse', 'fundCredit', 'fundCreditEdit', 'principalReturn', 'profitPayment'].includes(formAction.kind) || purchaseNeedsAccount || saleNeedsAccount
  ));
  const needsPaymentPreference = Boolean(formAction && (
    ['vehicle', 'purchase', 'purchasePayment', 'purchaseRefund', 'expense', 'expensePayment', 'expenseRefund', 'sale', 'saleReceipt', 'saleRefund', 'saleReverse', 'fundCredit', 'principalReturn'].includes(formAction.kind) || purchaseNeedsAccount || saleNeedsAccount
  ));

  const accountsQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.accounts(user.id, currentCompany.id) : ['companies', 'unavailable', ...PHASE5_ROOT, 'accounts'],
    queryFn: ({ signal }) => currentCompany ? accountingAccounts(currentCompany.id, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && moduleOn(ACCOUNTING_MODULE) && (needsCashAccount || isFundRoute),
    retry: false,
  });
  const preferenceQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.paymentPreference(user.id, currentCompany.id) : ['companies', 'unavailable', ...PHASE5_ROOT, 'payment-account-preference'],
    queryFn: ({ signal }) => currentCompany ? phase5Api.paymentAccountPreference(currentCompany.id, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && moduleOn(ACCOUNTING_MODULE) && needsPaymentPreference,
    retry: false,
  });
  const investorsQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.investors(user.id, currentCompany.id, 1) : ['companies', 'unavailable', ...PHASE5_ROOT, 'investors'],
    queryFn: async ({ signal }) => {
      if (!currentCompany) throw new Error('A Company is required.');
      let pageNumber = 1;
      let result = await phase5Api.investors(currentCompany.id, pageNumber, signal);
      const investors = [...result.results];
      while (result.next) {
        result = await phase5Api.investors(currentCompany.id, ++pageNumber, signal);
        investors.push(...result.results);
      }
      return investors;
    },
    enabled: canRead && (isFundRoute || isLedgerRoute || (investmentOn && (isVehicleRoute || isSalesRoute || Boolean(formAction && ['vehicle', 'vehicleEdit', 'purchase', 'purchaseCorrection', 'purchasePayment', 'expense', 'fundCredit', 'fundCreditCorrection', 'principalReturn'].includes(formAction.kind))))),
    staleTime: 300_000,
    retry: false,
  });
  const vehicleIsSoldFilter = routeKey === 'Sold Vehicles' ? true : routeKey === 'Stock / Investor' ? false : undefined;
  const vehicleContextFilter: 'stock' | undefined = (routeKey === 'Stock / Investor' || routeKey === 'Sold Vehicles' || routeKey === 'Investor Ledger') ? 'stock' : undefined;
  const activeInvestorFilter = investmentOn && investorFilterId ? investorFilterId : undefined;
  const vehiclesQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.vehicles(user.id, currentCompany.id, page, branchId || undefined, debouncedSearch || undefined, vehicleIsSoldFilter, activeInvestorFilter, hasWorkersOnly || undefined, hasWorkersOnly ? (workerDate || undefined) : undefined, vehicleContextFilter) : ['companies', 'unavailable', ...PHASE5_ROOT, 'vehicles'],
    queryFn: ({ signal }) => currentCompany ? phase5Api.vehicles(currentCompany.id, { page, branchId: branchId || undefined, investorId: activeInvestorFilter, search: debouncedSearch || undefined, isSold: vehicleIsSoldFilter, hasWorkers: hasWorkersOnly ? true : undefined, workDate: hasWorkersOnly && workerDate ? workerDate : undefined, context: vehicleContextFilter }, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && needsVehicleList,
    placeholderData: (previousData) => previousData,
    retry: false,
  });
  const purchasesQuery = useQuery({
    queryKey: currentCompany && user && selectedVehicleId ? queryKeys.phase5.purchases(user.id, currentCompany.id, 1, undefined, selectedVehicleId) : ['companies', 'unavailable', ...PHASE5_ROOT, 'purchase', selectedVehicleId],
    queryFn: ({ signal }) => currentCompany && selectedVehicleId ? phase5Api.purchases(currentCompany.id, { page: 1, vehicleId: selectedVehicleId }, signal) : Promise.reject(new Error('A Vehicle is required.')),
    enabled: canRead && Boolean(selectedVehicleId) && (isVehicleRoute || formAction?.kind === 'sale'),
    retry: false,
  });
  const expensesQuery = useQuery({
    queryKey: currentCompany && user && selectedVehicleId ? queryKeys.phase5.expenses(user.id, currentCompany.id, selectedVehicleId, detailPage, branchId || undefined) : ['companies', 'unavailable', ...PHASE5_ROOT, 'expenses', selectedVehicleId],
    queryFn: ({ signal }) => currentCompany && selectedVehicleId ? phase5Api.expenses(currentCompany.id, selectedVehicleId, { page: detailPage, branchId: branchId || undefined }, signal) : Promise.reject(new Error('A Vehicle is required.')),
    enabled: canRead && Boolean(selectedVehicleId) && isVehicleRoute,
    retry: false,
  });
  const salesQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.sales(user.id, currentCompany.id, page, branchId || undefined, activeInvestorFilter, debouncedSearch || undefined, includeReversedSales) : ['companies', 'unavailable', ...PHASE5_ROOT, 'sales'],
    queryFn: ({ signal }) => currentCompany ? phase5Api.sales(currentCompany.id, { page, branchId: branchId || undefined, investorId: activeInvestorFilter, search: debouncedSearch || undefined, includeReversed: includeReversedSales }, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && isSalesRoute,
    placeholderData: (previousData) => previousData,
    retry: false,
  });
  const operationalSummaryQuery = useQuery({
    queryKey: currentCompany && user ? ['companies', user.id, currentCompany.id, 'vehicle-management', 'operational-summary', branchId || null] : ['companies', 'unavailable', ...PHASE5_ROOT, 'operational-summary'],
    queryFn: ({ signal }) => currentCompany ? phase5Api.operationalSummary(currentCompany.id, { branchId: branchId || undefined }, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && moduleOn(VEHICLE_MODULE) && (isSalesRoute || routeKey === 'Running Capital'),
    retry: false,
  });
  const stockSummaryQuery = useQuery({
    queryKey: ['companies', user?.id, currentCompany?.id, 'vehicle-management', 'stock-summary', branchId || null],
    queryFn: ({ signal }) => currentCompany
      ? phase5Api.vehicleRegister(currentCompany.id, { context: 'stock', branchId: branchId || undefined }, signal)
      : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && moduleOn(VEHICLE_MODULE) && (routeKey === 'Stock / Investor' || routeKey === 'Sold Vehicles'),
    retry: false,
    select: (response) => response.summary,
  });
  const selectedListVehicle = vehiclesQuery.data?.results.find((vehicle) => vehicle.id === selectedVehicleId);
  const requestedVehicleQuery = useQuery({
    queryKey: currentCompany && user && selectedVehicleId
      ? queryKeys.phase5.vehicle(user.id, currentCompany.id, selectedVehicleId)
      : ['companies', 'unavailable', ...PHASE5_ROOT, 'vehicle-detail'],
    queryFn: ({ signal }) => currentCompany && selectedVehicleId
      ? phase5Api.vehicle(currentCompany.id, selectedVehicleId, signal)
      : Promise.reject(new Error('A Company and Vehicle are required.')),
    enabled: canRead && isVehicleRoute && Boolean(selectedVehicleId) && !selectedListVehicle,
    retry: false,
  });
  const selectedVehicle = selectedListVehicle ?? (
    selectedVehicleId ? requestedVehicleQuery.data ?? null : null
  );
  const selectedSaleId = selectedVehicle?.sale_id ?? null;
  const saleDetailQuery = useQuery({
    queryKey: currentCompany && user && selectedSaleId ? queryKeys.phase5.sale(user.id, currentCompany.id, selectedSaleId) : ['companies', 'unavailable', ...PHASE5_ROOT, 'sale-detail'],
    queryFn: ({ signal }) => currentCompany && selectedSaleId ? phase5Api.sale(currentCompany.id, selectedSaleId, signal) : Promise.reject(new Error('A Sale is required.')),
    enabled: canRead && Boolean(selectedSaleId) && isVehicleRoute,
    retry: false,
  });
  const financialPositionQuery = useQuery({
    queryKey: currentCompany && user && selectedVehicleId ? queryKeys.phase5.vehicleFinancialPosition(user.id, currentCompany.id, selectedVehicleId) : ['companies', 'unavailable', ...PHASE5_ROOT, 'vehicle-financial-position'],
    queryFn: ({ signal }) => currentCompany && selectedVehicleId ? phase5Api.vehicleFinancialPosition(currentCompany.id, selectedVehicleId, signal) : Promise.reject(new Error('A Vehicle is required.')),
    enabled: canRead && Boolean(selectedVehicleId) && isVehicleRoute,
    retry: false,
  });
  const vehicleReversedSalesQuery = useQuery({
    queryKey: currentCompany && user && selectedVehicle?.registration
      ? queryKeys.phase5.sales(user.id, currentCompany.id, 1, undefined, undefined, selectedVehicle.registration, true)
      : ['companies', 'unavailable', ...PHASE5_ROOT, 'vehicle-reversed-sales'],
    queryFn: ({ signal }) => currentCompany && selectedVehicle?.registration
      ? phase5Api.sales(currentCompany.id, { page: 1, search: selectedVehicle.registration, includeReversed: true }, signal)
      : Promise.reject(new Error('Vehicle registration is required.')),
    enabled: canRead && Boolean(selectedVehicleId) && Boolean(selectedVehicle?.registration) && isVehicleRoute,
    retry: false,
    select: (data) => data.results.filter((s) => s.vehicle_id === selectedVehicleId && Boolean(s.is_reversed)),
  });
  const positionInvestorId = financialPositionQuery.data?.investor_id ?? null;
  const positionInvestorSummaryQuery = useQuery({
    queryKey: currentCompany && user && positionInvestorId
      ? queryKeys.phase5.fundSummary(user.id, currentCompany.id, undefined, positionInvestorId)
      : ['companies', 'unavailable', ...PHASE5_ROOT, 'position-investor-fund-summary'],
    queryFn: ({ signal }) => currentCompany && positionInvestorId
      ? phase5Api.fundSummary(currentCompany.id, { investorId: positionInvestorId }, signal)
      : Promise.reject(new Error('Investor id is required.')),
    enabled: canRead && isVehicleRoute && Boolean(positionInvestorId) && investmentOn,
    retry: false,
  });
  const positionInvestorOverdraft = (() => {
    const avail = positionInvestorSummaryQuery.data?.available_amount;
    if (!avail) return null;
    const trimmed = avail.trim();
    if (!trimmed.startsWith('-')) return null;
    try {
      const c = moneyCents(trimmed.slice(1));
      return c > 0n ? moneyFromCents(c) : null;
    } catch {
      return null;
    }
  })();
  const lossResultId = financialPositionQuery.data?.confirmed_result?.result_kind === 'LOSS' && financialPositionQuery.data.confirmed_result.is_current
    ? financialPositionQuery.data.confirmed_result.id
    : null;
  const lossOffsetOptionsQuery = useQuery({
    queryKey: currentCompany && user && lossResultId
      ? ['companies', user.id, currentCompany.id, 'phase8', 'loss-offset-targets', lossResultId]
      : ['companies', 'unavailable', 'phase8', 'loss-offset-targets'],
    queryFn: ({ signal }) => currentCompany && lossResultId
      ? phase5Api.investorProfitLossOffsetOptions(currentCompany.id, lossResultId, signal)
      : Promise.reject(new Error('A current Investor Loss result is required.')),
    enabled: canRead && Boolean(lossResultId) && isVehicleRoute,
    retry: false,
  });
  const investors = investorsQuery.data ?? [];
  const accounts = (accountsQuery.data ?? []) as AccountingAccount[];
  const vehicles = vehiclesQuery.data?.results ?? [];
  const purchase = purchasesQuery.data?.results[0] ?? null;
  const expenses = expensesQuery.data?.results ?? [];
  const sales = salesQuery.data?.results ?? [];
  const expenseRefundExpense = formAction?.kind === 'expenseRefund'
    ? expenses.find((expense) => expense.id === formAction.targetId) ?? null
    : null;
  const refundHasExcess = (() => {
    if (!expenseRefundExpense || formAction?.kind !== 'expenseRefund') return false;
    try { return moneyCents(formValues.amount ?? '0.00') > moneyCents(expenseRefundExpense.net_paid); } catch { return false; }
  })();
  const refundExcessAmount = (() => {
    if (!refundHasExcess || !expenseRefundExpense) return null;
    try {
      return moneyFromCents(moneyCents(formValues.amount ?? '0.00') - moneyCents(expenseRefundExpense.net_paid));
    } catch {
      return null;
    }
  })();
  const categoriesQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.categories(user.id, currentCompany.id) : ['companies', 'unavailable', ...PHASE5_ROOT, 'income-categories'],
    queryFn: ({ signal }) => currentCompany ? accountingCategories(currentCompany.id, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && moduleOn(ACCOUNTING_MODULE) && (refundHasExcess || formAction?.kind === 'expense' || formAction?.kind === 'saleReverse'),
    retry: false,
  });
  const allCategories = (categoriesQuery.data ?? []) as AccountingCategory[];
  const incomeCategories = allCategories.filter((category) => category.kind === 'INCOME' && category.is_active);
  const allowedInvestorId = purchase?.investor_id ?? expenses.find((expense) => expense.investor_id)?.investor_id ?? '';
  const visibleInvestors = allowedInvestorId ? investors.filter((investor) => investor.id === allowedInvestorId) : investors;

  const fundCreditsQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.fundCredits(user.id, currentCompany.id, page, branchId || undefined, investorFilterId || undefined) : ['companies', 'unavailable', ...PHASE5_ROOT, 'fund-credits'],
    queryFn: ({ signal }) => currentCompany ? phase5Api.fundCredits(currentCompany.id, { page, branchId: branchId || undefined, investorId: investorFilterId || undefined }, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && isFundRoute,
    retry: false,
  });
  const fundSummaryQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.fundSummary(user.id, currentCompany.id, branchId || undefined, investorFilterId || undefined) : ['companies', 'unavailable', ...PHASE5_ROOT, 'fund-summary'],
    queryFn: ({ signal }) => currentCompany ? phase5Api.fundSummary(currentCompany.id, { branchId: branchId || undefined, investorId: investorFilterId || undefined }, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && isFundRoute,
    retry: false,
  });
  const interimOverviewQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.interimOverview(user.id, currentCompany.id, branchId || undefined, investorFilterId || undefined) : ['companies', 'unavailable', ...PHASE5_ROOT, 'interim-overview'],
    queryFn: ({ signal }) => currentCompany ? phase5Api.interimOverview(currentCompany.id, { branchId: branchId || undefined, investorId: investorFilterId || undefined }, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && isFundRoute && typeof phase5Api.interimOverview === 'function',
    retry: false,
  });
  const returnsQuery = useQuery({
    queryKey: currentCompany && user ? queryKeys.phase5.principalReturns(user.id, currentCompany.id, returnsPage, branchId || undefined, investorFilterId || undefined) : ['companies', 'unavailable', ...PHASE5_ROOT, 'principal-returns'],
    queryFn: ({ signal }) => currentCompany ? phase5Api.principalReturns(currentCompany.id, { page: returnsPage, branchId: branchId || undefined, investorId: investorFilterId || undefined }, signal) : Promise.reject(new Error('A Company is required.')),
    enabled: canRead && isFundRoute,
    retry: false,
  });

  const startForm = (kind: FormKind, targetId?: string) => {
    setMessage(null);
    setVehicleImageFile(null);
    setRemoveVehicleImage(false);
    expenseModeTouchedRef.current = false;
    committedVehiclePatchRef.current = null;
    setFormAction({ kind, targetId });
    mutation.reset();
    const defaults: Record<string, string> = { effective_at: localDateTime(), sold_at: localDateTime(), amount: '', purchase_cost: '', sale_price: '', investor_fund_amount: '', running_capital_amount: '', initial_payment_amount: '', initial_receipt_amount: '', initial_receipt_reference: '' };
    if (kind === 'vehicle') {
      defaults.branch_id = branchId || branches[0]?.id || '';
      defaults.account_id = preferenceQuery.data?.account_id ?? '';
      defaults.purchased_at = localDateTime();
    }
    if (kind === 'vehicleEdit' && selectedVehicle) {
      defaults.registration = selectedVehicle.registration;
      defaults.model = selectedVehicle.model;
      defaults.expected_selling_price = selectedVehicle.expected_selling_price ?? '';
      if (purchase) {
        defaults.purchase_cost = purchase.purchase_cost;
        defaults.seller_name = purchase.seller_name;
        defaults.seller_phone = purchase.seller_phone ?? '';
        defaults.investor_id = purchase.investor_id ?? '';
        defaults.investor_fund_amount = purchase.investor_fund_amount ?? '0.00';
        defaults.running_capital_amount = purchase.running_capital_amount ?? '0.00';
        if (purchase.purchased_at) {
          const ist = istDateTimeLocal(purchase.purchased_at);
          if (ist) defaults.purchased_at = ist;
        }
      }
    }
    if (kind === 'purchaseCorrection' && purchase) {
      defaults.purchase_cost = purchase.purchase_cost;
      defaults.seller_name = purchase.seller_name;
      defaults.seller_phone = purchase.seller_phone ?? '';
      defaults.investor_id = purchase.investor_id ?? '';
      defaults.investor_fund_amount = purchase.investor_fund_amount ?? '0.00';
      defaults.running_capital_amount = purchase.running_capital_amount ?? '0.00';
      if (purchase.purchased_at) {
        const ist = istDateTimeLocal(purchase.purchased_at);
        if (ist) defaults.purchased_at = ist;
      }
    }
    if (kind === 'fundCredit' || kind === 'principalReturn') {
      defaults.branch_id = branchId || branches[0]?.id || '';
      defaults.investor_id = targetId || investorFilterId || '';
      defaults.account_id = preferenceQuery.data?.account_id ?? '';
    }
    if (kind === 'fundCreditEdit') {
      const credit = fundCreditsQuery.data?.results.find((row) => row.id === targetId);
      defaults.mode = 'REVERSE_AND_REPLACE';
      defaults.amount = credit?.amount ?? '';
      defaults.account_id = credit?.account_id ?? preferenceQuery.data?.account_id ?? '';
      defaults.reference = credit?.reference ?? '';
      defaults.reason = '';
      if (credit?.effective_at) {
        const ist = istDateTimeLocal(credit.effective_at);
        if (ist) defaults.effective_at = ist;
      }
    }
    if (kind === 'investorEdit') defaults.name = investors.find((row) => row.id === targetId)?.name ?? '';
    if (kind === 'purchase' || kind === 'expense') {
      defaults.investor_id = allowedInvestorId || '';
      defaults.account_id = preferenceQuery.data?.account_id ?? '';
      if (kind === 'expense') {
        defaults.pay_now = moduleOn(ACCOUNTING_MODULE) ? '1' : '';
      }
    }
    if (kind === 'expenseCorrection') {
      const targetExpense = expenses.find((row) => row.id === targetId);
      defaults.amount = targetExpense?.original_amount ?? targetExpense?.amount ?? '';
      defaults.category_id = targetExpense?.category_id ?? '';
      defaults.description = targetExpense?.description ?? '';
      defaults.investor_id = targetExpense?.investor_id ?? '';
      defaults.reason = '';
      if (targetExpense?.effective_at) {
        const ist = istDateTimeLocal(targetExpense.effective_at);
        if (ist) defaults.effective_at = ist;
      }
    }
    if (kind === 'expenseReverse' || kind === 'saleReverse' || kind === 'purchaseReverse' || kind === 'vehicleDeactivate' || kind === 'vehicleReassignInvestor') {
      defaults.reason = '';
    }
    if (kind === 'purchaseReverse') {
      defaults.deactivate_vehicle = 'true';
    }
    if (kind === 'vehicleReassignInvestor') {
      defaults.target_investor_id = purchase?.investor_id ?? '';
    }
    if (kind === 'saleReverse') {
      defaults.cancellation_fee = '0.00';
      defaults.cancellation_income_category_id = '';
    }
    if (kind === 'saleCorrection') {
      const targetSale = (saleDetailQuery.data?.id === targetId ? saleDetailQuery.data : null)
        ?? sales.find((row) => row.id === targetId);
      defaults.sale_price = targetSale?.sale_price ?? '';
      defaults.buyer_name = targetSale?.buyer_name ?? '';
      defaults.buyer_phone = targetSale?.buyer_phone ?? '';
      defaults.is_handed_over = targetSale?.is_handed_over === false ? 'false' : 'true';
      if (targetSale?.sold_at) {
        const ist = istDateTimeLocal(targetSale.sold_at);
        if (ist) defaults.sold_at = ist;
      }
      if (targetSale?.handover_at) {
        const ist = istDateTimeLocal(targetSale.handover_at);
        if (ist) defaults.handover_at = ist;
      }
      defaults.reason = '';
    }
    if (kind === 'saleRefund') {
      const targetSale = (saleDetailQuery.data?.id === targetId ? saleDetailQuery.data : null)
        ?? sales.find((row) => row.id === targetId);
      if (targetSale && moneyCents(targetSale.recovered_investor_principal ?? '0.00') > 0n) {
        defaults.investor_principal_amount = '0.00';
      }
    }
    if (kind === 'overdraftRefill') {
      defaults.reason = '';
    }
    if (['purchasePayment', 'purchaseRefund', 'purchaseReverse', 'expensePayment', 'expenseRefund', 'sale', 'saleReceipt', 'saleRefund', 'saleReverse'].includes(kind)) {
      defaults.account_id = preferenceQuery.data?.account_id ?? '';
    }
    if (kind === 'sale') {
      defaults.is_handed_over = 'true';
      defaults.handover_at = defaults.sold_at;
    }
    if (kind === 'saleHandover') {
      defaults.handover_at = localDateTime();
      defaults.note = '';
    }
    setFormValues(defaults);
    setExpenseInventory(EMPTY_INVENTORY_ATTACHMENT);
    setExpenseDraftRows([makeExpenseDraftRow('manual')]);
  };
  const startEditWithSoldGuard = (kind: FormKind, targetId?: string) => {
    if (selectedVehicle?.is_sold) {
      setSoldEditWarning({ kind, targetId });
      return;
    }
    startForm(kind, targetId);
  };
  const closeForm = () => {
    const wasVehicleRegistration = formAction?.kind === 'vehicle';
    setFormAction(null);
    setFormValues({});
    setVehicleImageFile(null);
    setRemoveVehicleImage(false);
    expenseModeTouchedRef.current = false;
    committedVehiclePatchRef.current = null;
    setExpenseInventory(EMPTY_INVENTORY_ATTACHMENT);
    setExpenseDraftRows([makeExpenseDraftRow('manual')]);
    mutation.reset();
    if (wasVehicleRegistration) {
      onRegistrationClose?.();
    }
  };

  useEffect(() => {
    if (initialVehicleId) {
      setSelectedVehicleId(initialVehicleId);
    }
  }, [initialVehicleId]);

  const startFormRef = useRef(startForm);
  startFormRef.current = startForm;

  useEffect(() => {
    if (!openRegistration) {
      handledOpenRegRef.current = false;
      return;
    }
    if (routeKey === 'Stock / Investor' && !handledOpenRegRef.current) {
      handledOpenRegRef.current = true;
      startFormRef.current('vehicle');
    }
  }, [openRegistration, routeKey]);

  useEffect(() => {
    if (!formAction || !['vehicle', 'fundCredit', 'principalReturn'].includes(formAction.kind)) return;
    const defaultBranchId = branchId || branches[0]?.id || '';
    if (!defaultBranchId) return;
    setFormValues((previous) => previous.branch_id ? previous : { ...previous, branch_id: defaultBranchId });
  }, [formAction, branchId, branches]);

  const refundDestinationBlocked = formAction?.kind === 'expenseRefund' && refundHasExcess && (
    categoriesQuery.isLoading || Boolean(categoriesQuery.error) || incomeCategories.length === 0 ||
    !formValues.excess_income_category_id || !formValues.excess_income_description?.trim()
  );

  const isSoldVehicleSettled = Boolean(
    selectedVehicle?.is_sold && financialPositionQuery.data && (
      financialPositionQuery.data.investor_responsibility?.status === 'ENDED'
      || moneyCents(financialPositionQuery.data.confirmed_result?.investor_profit_paid ?? '0.00') > 0n
      || moneyCents(financialPositionQuery.data.confirmed_result?.investor_loss_offset_applied ?? '0.00') > 0n
      || moneyCents(financialPositionQuery.data.confirmed_result?.investor_overdraft_refill_applied ?? '0.00') > 0n
      || moneyCents(financialPositionQuery.data.confirmed_result?.investor_future_adjustment_applied ?? '0.00') > 0n
    )
  );

  useEffect(() => {
    if (
      formAction?.kind !== 'expense'
      || !formAction.targetId
      || selectedVehicle?.id !== formAction.targetId
      || !selectedVehicle.is_sold
      || !financialPositionQuery.isSuccess
      || !isSoldVehicleSettled
      || expenseModeTouchedRef.current
    ) {
      return;
    }
    setFormValues((previous) => {
      if (previous.funding_mode === 'POST_SETTLEMENT' && !previous.investor_id) return previous;
      return { ...previous, funding_mode: 'POST_SETTLEMENT', investor_id: '' };
    });
  }, [formAction, selectedVehicle?.id, selectedVehicle?.is_sold, financialPositionQuery.isSuccess, isSoldVehicleSettled]);

  useEffect(() => {
    if (!formAction) return;
    if (!['vehicle', 'purchase', 'purchasePayment', 'purchaseRefund', 'expense', 'expensePayment', 'expenseRefund', 'saleReceipt', 'saleRefund', 'saleReverse', 'fundCredit', 'principalReturn'].includes(formAction.kind)) return;
    const activeAccounts = ((accountsQuery.data ?? []) as AccountingAccount[]).filter((account) => account.is_active);
    const defaultAccountId = preferenceQuery.data?.account_id || (activeAccounts.length === 1 ? activeAccounts[0].id : '');
    if (!defaultAccountId) return;
    setFormValues((previous) => previous.account_id ? previous : { ...previous, account_id: defaultAccountId });
  }, [formAction, preferenceQuery.data?.account_id, accountsQuery.data]);

  const mutation = useMutation({
    mutationFn: async ({ action, values }: { action: FormAction; values: Record<string, string> }) => {
      if (!currentCompany || !user) throw new Error('An authenticated Company session is required.');
      if (action.kind === 'overdraftRefill') {
        if (!currentCompany || !user || !action.targetId) throw new Error('Reload the confirmed Investor result before refilling overdraft.');
        return phase5Api.recordInvestorProfitOverdraftRefill(currentCompany.id, user.id, action.targetId, {
          ...(values.amount?.trim() ? { amount: values.amount.trim() } : {}),
          reason: (values.reason ?? '').trim(),
          ...(values.effective_at ? { effective_at: toIso(values.effective_at) } : {}),
        });
      }
      if (action.kind === 'profitPayment') {
        if (!currentCompany || !user || !action.targetId) throw new Error('Reload the confirmed Investor result before paying it.');
        return phase5Api.recordInvestorVehicleProfitPayment(currentCompany.id, user.id, action.targetId, {
          account_id: values.account_id,
          amount: values.amount,
          effective_at: toIso(values.effective_at),
          description: values.description?.trim() || undefined,
        });
      }
      if (action.kind === 'vehicleEdit') {
        if (!selectedVehicle || !action.targetId) throw new Error('Reload the Vehicle before editing.');
        const committed = committedVehiclePatchRef.current?.vehicleId === action.targetId
          ? committedVehiclePatchRef.current
          : null;
        const baselineReg = (committed?.registration ?? selectedVehicle.registration).trim().toUpperCase();
        const baselineModel = (committed?.model ?? selectedVehicle.model).trim();
        const baselineExpectedPrice = committed ? committed.expectedSellingPrice : (selectedVehicle.expected_selling_price ?? null);
        const nextReg = (values.registration ?? selectedVehicle.registration).trim().toUpperCase();
        const nextModel = (values.model ?? selectedVehicle.model).trim();
        if (!nextReg || !nextModel) {
          throw new Error('Registration number and vehicle model are required.');
        }
        const rawExpectedPrice = (values.expected_selling_price ?? '').trim();
        let nextExpectedPrice: string | null = null;
        if (rawExpectedPrice !== '') {
          const expectedCents = moneyCents(rawExpectedPrice);
          if (expectedCents <= 0n) {
            throw new Error('Expected / Asking selling price must be greater than zero, or leave it blank.');
          }
          nextExpectedPrice = moneyFromCents(expectedCents);
        }

        const prevDate = purchase?.purchased_at ? istDateTimeLocal(purchase.purchased_at) : '';
        let purchasePatchPayload: Record<string, unknown> | null = null;
        if (purchase) {
          const checkInvestor = companyAccountant && investmentOn;
          const validated = validatePurchaseFundingInputs(
            values.purchase_cost || purchase.purchase_cost,
            values.investor_fund_amount || '0.00',
            values.investor_id ?? '',
            checkInvestor,
          );
          const nextSeller = (values.seller_name ?? '').trim();
          if (!nextSeller) throw new Error('Seller name is required.');
          const nextPhone = (values.seller_phone ?? '').trim();
          const nextRunning = values.running_capital_amount?.trim() ? values.running_capital_amount.trim() : purchase.running_capital_amount;
          const purchaseChanged =
            validated.cost !== purchase.purchase_cost ||
            nextSeller !== purchase.seller_name ||
            nextPhone !== (purchase.seller_phone ?? '') ||
            (checkInvestor && (validated.fund !== (purchase.investor_fund_amount ?? '0.00') || validated.investorId !== (purchase.investor_id ?? null))) ||
            (companyAccountant && nextRunning !== (purchase.running_capital_amount ?? '0.00')) ||
            ((values.purchased_at ?? '') !== '' && values.purchased_at !== prevDate);
          if (purchaseChanged) {
            const reason = (values.reason ?? '').trim() || 'Vehicle purchase details updated';
            purchasePatchPayload = {
              purchase_cost: validated.cost,
              ...(checkInvestor ? {
                investor_id: validated.investorId,
                investor_fund_amount: validated.fund,
              } : {}),
              ...(companyAccountant ? { running_capital_amount: nextRunning } : {}),
              seller_name: nextSeller,
              seller_phone: nextPhone,
              ...(values.purchased_at && values.purchased_at !== prevDate ? { purchased_at: toIso(values.purchased_at), allow_future_date: isFutureDateTime(values.purchased_at) } : {}),
              reason,
            };
          }
        }

        const regChanged = nextReg !== baselineReg;
        const modelChanged = nextModel !== baselineModel;
        const expectedPriceChanged = nextExpectedPrice !== baselineExpectedPrice;
        const imageChanged = Boolean(vehicleImageFile) || removeVehicleImage;
        let vehiclePatchedNow = false;
        if (regChanged || modelChanged || expectedPriceChanged || imageChanged) {
          let patchBody: unknown;
          if (vehicleImageFile) {
            const formData = new FormData();
            formData.append('registration', nextReg);
            formData.append('model', nextModel);
            if (expectedPriceChanged) {
              formData.append('expected_selling_price', nextExpectedPrice ?? '');
            }
            formData.append('image', vehicleImageFile);
            patchBody = formData;
          } else {
            patchBody = {
              registration: values.registration,
              model: values.model,
              ...(expectedPriceChanged ? { expected_selling_price: nextExpectedPrice } : {}),
              ...(removeVehicleImage ? { remove_image: true } : {}),
            };
          }
          await phase5Mutation<unknown>(currentCompany.id, user.id, 'vehicle-management', `vehicles/${action.targetId}/`, patchBody, 'PATCH');
          vehiclePatchedNow = true;
          committedVehiclePatchRef.current = {
            vehicleId: action.targetId,
            registration: nextReg,
            model: nextModel,
            expectedSellingPrice: nextExpectedPrice,
          };
          setVehicleImageFile(null);
          setRemoveVehicleImage(false);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase5'] }),
            queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'vehicle-management', 'register-summary'] }),
          ]);
        }
        if (purchase && purchasePatchPayload) {
          try {
            await phase5Mutation<unknown>(currentCompany.id, user.id, 'vehicle-management', `purchases/${purchase.id}/corrections/`, purchasePatchPayload, 'POST');
          } catch (purchaseErr) {
            if (vehiclePatchedNow) {
              const detail = purchaseErr instanceof Error ? purchaseErr.message : 'Purchase update failed.';
              throw new Error(`Vehicle details were saved, but updating the purchase failed: ${detail}`, { cause: purchaseErr });
            }
            throw purchaseErr;
          }
        }
        return null;
      }
      if (action.kind === 'expense') {
        if (!selectedVehicle || selectedVehicle.id !== action.targetId) {
          throw new Error('Reload the Vehicle before adding an expense.');
        }
        const effectiveAtIso = toIso(values.effective_at);
        const isPostSettlement = Boolean(selectedVehicle.is_sold && values.funding_mode === 'POST_SETTLEMENT');
        const isCompanyOnly = isPostSettlement || (companyAccountant && values.funding_mode === 'COMPANY_ONLY');
        const sharedInvestorId = isCompanyOnly ? null : (values.investor_id || null);
        const buildExpensePayload = (row: ExpenseDraftRow, index: number) => {
          const isInv = row.mode === 'inventory' || Boolean(row.inventory.productId);
          if (isInv) {
            if (!row.inventory.productId) {
              throw new Error(`Select an inventory product for item #${index + 1}.`);
            }
            return {
              description: row.description.trim(),
              ...(row.category_id ? { category_id: row.category_id } : {}),
              inventory_product_id: row.inventory.productId,
              inventory_quantity: row.inventory.quantity,
              inventory_price_type: row.inventory.priceType,
              fitting_charge: row.inventory.fittingCharge || '0.00',
              investor_id: sharedInvestorId,
              ...(isCompanyOnly ? { company_only: true } : {}),
              ...(isPostSettlement ? { post_settlement: true } : {}),
              effective_at: effectiveAtIso,
            };
          }
          const amt = row.amount.trim();
          if (!amt || !isPositiveMoney(amt)) {
            throw new Error(`Enter a valid positive amount for item #${index + 1}.`);
          }
          return {
            amount: amt,
            description: row.description.trim(),
            ...(row.category_id ? { category_id: row.category_id } : {}),
            ...(row.supplier_id ? { supplier_id: row.supplier_id } : {}),
            investor_id: sharedInvestorId,
            ...(isCompanyOnly ? { company_only: true } : {}),
            ...(isPostSettlement ? { post_settlement: true } : {}),
            effective_at: effectiveAtIso,
          };
        };
        const selectedSubmitInvestor =
          !isCompanyOnly && !isPostSettlement && sharedInvestorId
            ? investors.find((inv) => inv.id === sharedInvestorId) ?? null
            : null;
        const resolvedPayAccountId =
          selectedSubmitInvestor?.default_fund_account_id || values.account_id || '';
        const hasActiveAccounts = accounts.some((acc) => acc.is_active);
        const payNow = values.pay_now === '1' && (Boolean(resolvedPayAccountId) || hasActiveAccounts);
        if (payNow && !resolvedPayAccountId) {
          throw new Error('Select a Cash / Bank account to pay this expense immediately.');
        }
        const postExpensePayments = async (createdRows: Array<{ id?: string; amount?: string }>) => {
          if (!payNow || !resolvedPayAccountId || createdRows.length === 0) return;
          const baseRef = (values.pay_reference ?? '').trim();
          try {
            for (let rowIdx = 0; rowIdx < createdRows.length; rowIdx += 1) {
              const row = createdRows[rowIdx];
              if (!row.id || !row.amount) continue;
              const paymentRef = baseRef
                ? (createdRows.length > 1 ? `${baseRef} (${rowIdx + 1})` : baseRef)
                : `Direct payment · ${row.id.slice(0, 8).toUpperCase()}`;
              await phase5Mutation<unknown>(
                currentCompany.id,
                user.id,
                'vehicle-management',
                `expenses/${row.id}/installments/`,
                {
                  account_id: resolvedPayAccountId,
                  amount: row.amount,
                  reference: paymentRef,
                  effective_at: effectiveAtIso,
                },
                'POST',
              );
            }
          } catch (payErr) {
            await Promise.all([
              queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase5'] }),
              queryClient.invalidateQueries({ queryKey: queryKeys.accountingBase(user.id, currentCompany.id) }),
              queryClient.invalidateQueries({ queryKey: queryKeys.inventory.base(user.id, currentCompany.id) }),
            ]);
            const detail = payErr instanceof Error ? payErr.message : 'Immediate payment failed.';
            throw new Error(`Expense was recorded, but immediate payment failed: ${detail}`, { cause: payErr });
          }
        };
        if (expenseDraftRows.length <= 1) {
          const row = expenseDraftRows[0] ?? makeExpenseDraftRow('manual');
          const singleBody = buildExpensePayload(row, 0);
          const created = await phase5Mutation<{ id?: string; amount?: string }>(
            currentCompany.id,
            user.id,
            'vehicle-management',
            `vehicles/${selectedVehicle.id}/expenses/`,
            singleBody,
            'POST',
          );
          await postExpensePayments(created?.id ? [created] : []);
          return created;
        }
        const items = expenseDraftRows.map((row, idx) => buildExpensePayload(row, idx));
        const batchResult = await phase5Mutation<{ results?: Array<{ id?: string; amount?: string }> }>(
          currentCompany.id,
          user.id,
          'vehicle-management',
          `vehicles/${selectedVehicle.id}/expenses/batch/`,
          { items },
          'POST',
        );
        await postExpensePayments(Array.isArray(batchResult?.results) ? batchResult.results : []);
        return batchResult;
      }
      const command = buildCommand(action, values, { selectedVehicle, purchase, expenses, sales, saleDetail: saleDetailQuery.data ?? null, investors, investorFilterId, branches, companyAccountant, investmentOn, expenseInventory });
      let submitBody: unknown = command.body;
      if ((action.kind === 'vehicle' || action.kind === 'purchase') && vehicleImageFile && command.body && typeof command.body === 'object') {
        const formData = new FormData();
        Object.entries(command.body as Record<string, unknown>).forEach(([key, val]) => {
          if (val !== undefined && val !== null) {
            formData.append(key, String(val));
          }
        });
        formData.append('image', vehicleImageFile);
        submitBody = formData;
      }
      return phase5Mutation<unknown>(currentCompany.id, user.id, command.module, command.suffix, submitBody, command.method ?? 'POST');
    },
    onSuccess: async (_data, variables) => {
      if (!currentCompany || !user) return;
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase5'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase8'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'vehicle-management', 'operational-summary'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'vehicle-management', 'stock-summary'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'vehicle-management', 'register-summary'] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.accountingBase(user.id, currentCompany.id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.inventory.base(user.id, currentCompany.id) }),
        queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', user.id, currentCompany.id] }),
      ]);
      if (
        (variables.action.kind === 'saleReverse' && routeKey === 'Sold Vehicles')
        || variables.action.kind === 'vehicleDeactivate'
        || (variables.action.kind === 'purchaseReverse' && variables.values.deactivate_vehicle !== 'false')
      ) {
        setSelectedVehicleId(null);
      }
      setMessage('Saved successfully. The latest server records are refreshing.');
      closeForm();
    },
  });
  const resultConfirmationMutation = useMutation({
    mutationFn: ({ vehicleId, sourceVersion, reason, loss }: { vehicleId: string; sourceVersion: string; reason: string; loss?: ConfirmedLossAllocation }) => {
      if (!currentCompany || !user) throw new Error('An authenticated Company Accountant session is required.');
      return phase5Api.confirmVehicleResult(currentCompany.id, user.id, vehicleId, {
        expected_source_version: sourceVersion,
        reason,
        ...loss,
      });
    },
    onSuccess: async (_result, variables) => {
      if (!currentCompany || !user) return;
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.phase5.vehicleFinancialPosition(user.id, currentCompany.id, variables.vehicleId) }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'accounting'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase8'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase5', 'fund-summary'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase5', 'vehicles'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase5', 'sales'] }),
      ]);
    },
  });
  const profitLossOffsetMutation = useMutation({
    mutationFn: ({ lossResultId: targetLossResultId, profitResultId, amount, reason }: {
      lossResultId: string; profitResultId: string; amount: string; reason: string;
    }) => {
      if (!currentCompany || !user) throw new Error('An authenticated Accountant session is required.');
      return phase5Api.recordInvestorProfitLossOffset(
        currentCompany.id,
        user.id,
        targetLossResultId,
        { profit_result_id: profitResultId, amount, reason },
      );
    },
    onSuccess: async () => {
      if (!currentCompany || !user) return;
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: ['companies', user.id, currentCompany.id, 'phase5', 'vehicle-financial-position'],
        }),
        queryClient.invalidateQueries({
          queryKey: ['companies', user.id, currentCompany.id, 'phase8', 'investor-profit-periods'],
        }),
        queryClient.invalidateQueries({
          queryKey: ['companies', user.id, currentCompany.id, 'phase8', 'loss-offset-targets'],
        }),
      ]);
      setMessage('Loss offset recorded. No Cash/Bank movement was created.');
    },
  });
  const endResponsibilityMutation = useMutation({
    mutationFn: ({ vehicleId, reason }: { vehicleId: string; reason: string }) => {
      if (!currentCompany || !user) throw new Error('An authenticated Company Accountant session is required.');
      return phase5Api.endVehicleInvestorResponsibility(currentCompany.id, user.id, vehicleId, reason);
    },
    onSuccess: async (_result, variables) => {
      if (!currentCompany || !user) return;
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.phase5.vehicleFinancialPosition(user.id, currentCompany.id, variables.vehicleId) }),
        queryClient.invalidateQueries({ queryKey: ['companies', user.id, currentCompany.id, 'phase5', 'vehicles'] }),
      ]);
      setMessage('Vehicle Investor responsibility ended. Financial history remains preserved.');
    },
  });

  const resetSubMutationsRef = useRef(() => {});
  resetSubMutationsRef.current = () => {
    resultConfirmationMutation.reset();
    profitLossOffsetMutation.reset();
    endResponsibilityMutation.reset();
  };
  const resetMainMutationRef = useRef(() => {});
  resetMainMutationRef.current = () => {
    mutation.reset();
  };

  useEffect(() => {
    resetSubMutationsRef.current();
  }, [selectedVehicleId]);

  useEffect(() => {
    if (prevRouteKeyRef.current === routeKey) return;
    prevRouteKeyRef.current = routeKey;
    setPage(1);
    setReturnsPage(1);
    setDetailPage(1);
    setSelectedVehicleId(initialVehicleId);
    setFormAction(null);
    setFormValues({});
    setVehicleImageFile(null);
    setRemoveVehicleImage(false);
    committedVehiclePatchRef.current = null;
    setExpenseInventory(EMPTY_INVENTORY_ATTACHMENT);
    setSoldEditWarning(null);
    setMessage(null);
    resetMainMutationRef.current();
    resetSubMutationsRef.current();
  }, [routeKey, initialVehicleId]);

  const expenseBranchProducts = useInventoryProducts(
    user?.id ?? '',
    {
      companyId: currentCompany?.id ?? '',
      branchId: selectedVehicle?.branch_id ?? '',
      isActive: true,
      page: 1,
    },
    { enabled: Boolean(formAction?.kind === 'expense' && currentCompany?.id && user?.id && selectedVehicle?.branch_id) },
  );
  const branchProductsList = expenseBranchProducts.data?.results ?? [];
  const expenseRowCalcs = expenseDraftRows.map((row) => {
    const selectedProd =
      (row.inventory.selectedProduct?.id === row.inventory.productId
        ? row.inventory.selectedProduct
        : undefined) ??
      branchProductsList.find((item) => item.id === row.inventory.productId);
    return computeInventoryTotal(
      selectedProd,
      row.inventory.quantity,
      row.inventory.priceType,
      row.inventory.fittingCharge,
    );
  });
  const hasAnyExpenseInvError =
    formAction?.kind === 'expense' &&
    expenseDraftRows.some(
      (row, idx) =>
        (row.mode === 'inventory' || Boolean(row.inventory.productId)) &&
        Boolean(row.inventory.productId && expenseRowCalcs[idx]?.stockError),
    );
  const expenseGrandTotalCents = expenseDraftRows.reduce((sum, row, idx) => {
    const isInv = row.mode === 'inventory' || Boolean(row.inventory.productId);
    if (isInv) {
      const totalStr = expenseRowCalcs[idx]?.totalStr;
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
  const selectedExpenseInvProduct =
    (expenseInventory.selectedProduct?.id === expenseInventory.productId
      ? expenseInventory.selectedProduct
      : undefined) ??
    branchProductsList.find(
      (item) => item.id === expenseInventory.productId,
    );
  const expenseInvCalc = computeInventoryTotal(
    selectedExpenseInvProduct,
    expenseInventory.quantity,
    expenseInventory.priceType,
    expenseInventory.fittingCharge,
  );
  const isInventoryExpense = formAction?.kind === 'expense' && Boolean(expenseInventory.productId);
  const formFields = formAction ? fieldsForAction(formAction, {
    branches: branchOptions,
    accounts,
    investors: ['fundCreditCorrection', 'vehicle', 'vehicleEdit', 'purchaseCorrection'].includes(formAction.kind) ? investors.filter((investor) => investor.is_active) : visibleInvestors,
    vehicles,
    purchase,
    sale: saleDetailQuery.data ?? sales.find((item) => item.id === formAction.targetId) ?? null,
    expense: expenses.find((item) => item.id === formAction.targetId) ?? null,
    fundCredit: fundCreditsQuery.data?.results.find((item) => item.id === formAction.targetId) ?? null,
    incomeCategories,
    companyAccountant,
    investmentOn,
    initialPaymentAmount: formValues.initial_payment_amount || '0.00',
    initialReceiptAmount: formValues.initial_receipt_amount || '0.00',
    investorFundAmount: formValues.investor_fund_amount || '0.00',
    refundAmount: formValues.amount || '0.00',
    cancellationFeeAmount: formValues.cancellation_fee || '0.00',
    investorProfitRemaining: financialPositionQuery.data?.confirmed_result?.investor_profit_remaining ?? '0.00',
    fundCreditEditMode: formValues.mode || 'REVERSE_AND_REPLACE',
    hideExpenseAmount: isInventoryExpense,
    isHandedOver: formValues.is_handed_over !== 'false',
  }) : [];

  const allModuleStatesLoaded = Boolean(moduleQuery.data);
  const canPayInvestorProfit = Boolean(
    allModuleStatesLoaded
      && moduleOn(VEHICLE_MODULE)
      && moduleOn(INVESTMENT_MODULE)
      && moduleOn(ACCOUNTING_MODULE)
      && (companyAccountant || currentCompany?.roles?.includes('accountant'))
      && (companyAccountant || branches.some((branch) => branch.id === saleDetailQuery.data?.branch_id))
      && financialPositionQuery.data?.investor_id
      && financialPositionQuery.data.confirmed_result?.is_current
      && financialPositionQuery.data.confirmed_result.result_kind === 'PROFIT'
      && moneyCents(financialPositionQuery.data.confirmed_result.investor_profit_remaining) > 0n,
  );
  const canCreateInvestorLossOffset = Boolean(
    allModuleStatesLoaded
      && moduleOn(VEHICLE_MODULE)
      && moduleOn(INVESTMENT_MODULE)
      && (companyAccountant || currentCompany?.roles?.includes('accountant'))
      && (companyAccountant || branches.some((branch) => branch.id === saleDetailQuery.data?.branch_id))
      && financialPositionQuery.data?.investor_id
      && financialPositionQuery.data.confirmed_result?.is_current
      && financialPositionQuery.data.confirmed_result.result_kind === 'LOSS',
  );
  const headerCopy: Record<RouteKey, { title: string; subtitle: string }> = {
    'Stock / Investor': { title: 'Stock / Investor Vehicles', subtitle: '' },
    'Sold Vehicles': { title: 'Sold Vehicles', subtitle: 'Sold stock vehicles, sale settlements, expenses and result confirmations.' },
    'Investor Fund': { title: 'Investor Fund', subtitle: 'Company-wide investor profiles and branch-tagged fund records.' },
    'Investor Ledger': { title: 'Investor Ledger', subtitle: 'Dynamic investor & vehicle inflows, outflows & row actions.' },
    'Vehicle Sales': { title: 'Vehicle Sales', subtitle: 'Confirmed sales and the current buyer balance for each vehicle.' },
    'Collections': { title: 'Collections', subtitle: 'Record actual buyer receipts against confirmed sales.' },
    'Sale Corrections & Refunds': { title: 'Sale Corrections & Refunds', subtitle: 'Record buyer refunds and audited sale-price corrections.' },
    'Running Capital': { title: 'Running Capital', subtitle: 'Inspect Company Running Capital allocations recorded against each stock vehicle.' },
  };
  const currentPage = isFundRoute ? fundCreditsQuery.data : isSalesRoute ? salesQuery.data : vehiclesQuery.data;
  const isLoading = moduleQuery.isLoading || (isFundRoute ? fundCreditsQuery.isLoading || investorsQuery.isLoading : isSalesRoute ? salesQuery.isLoading : isVehicleRoute ? vehiclesQuery.isLoading : false);
  const pageError = moduleQuery.error || (isFundRoute ? fundCreditsQuery.error || investorsQuery.error || fundSummaryQuery.error || returnsQuery.error : isSalesRoute ? salesQuery.error : isVehicleRoute ? vehiclesQuery.error || (selectedVehicleId ? requestedVehicleQuery.error || purchasesQuery.error || expensesQuery.error || saleDetailQuery.error || financialPositionQuery.error : null) : null);
  const vehicleSummary = operationalSummaryQuery.data;
  const fundSummary = fundSummaryQuery.data;
  const stockSummary = stockSummaryQuery.data;
  const kpiItems: PageKpiItem[] = routeKey === 'Investor Fund'
    ? [
      { label: 'Fund Credits', value: fundSummary ? formatMoney(fundSummary.credit_total) : '—' },
      { label: 'Principal Returned', value: fundSummary ? formatMoney(fundSummary.principal_return_total) : '—' },
      { label: 'Used', value: fundSummary ? formatMoney(fundSummary.used_total) : '—' },
      { label: 'Available', value: fundSummary ? formatMoney(fundSummary.available_amount) : '—' },
      { label: 'Total Investor Share', value: fundSummary?.investor_share_total != null ? formatMoney(fundSummary.investor_share_total) : '—' },
      { label: 'Profit Payable', value: fundSummary?.investor_profit_payable != null ? formatMoney(fundSummary.investor_profit_payable) : '—' },
    ]
    : routeKey === 'Stock / Investor'
      ? [
        { label: 'Total Stock Vehicles', value: stockSummary ? stockSummary.stock_count.toLocaleString('en-IN') : '—' },
        { label: 'Unsold', value: stockSummary ? (stockSummary.stock_count - stockSummary.stock_sold).toLocaleString('en-IN') : '—' },
        { label: 'Sold', value: stockSummary ? stockSummary.stock_sold.toLocaleString('en-IN') : '—' },
      ]
      : routeKey === 'Sold Vehicles'
        ? [
          { label: 'Sold Vehicles', value: stockSummary ? stockSummary.stock_sold.toLocaleString('en-IN') : '—' },
          { label: 'Total Stock Vehicles', value: stockSummary ? stockSummary.stock_count.toLocaleString('en-IN') : '—' },
          { label: 'Unsold', value: stockSummary ? (stockSummary.stock_count - stockSummary.stock_sold).toLocaleString('en-IN') : '—' },
        ]
      : routeKey === 'Vehicle Sales'
        ? [
          { label: 'Sold Vehicles', value: vehicleSummary ? vehicleSummary.sale_count.toLocaleString('en-IN') : '—' },
          { label: 'Current Sale Price', value: vehicleSummary ? formatMoney(vehicleSummary.current_sale_price_total) : '—' },
          { label: 'Net Buyer Receipts', value: vehicleSummary ? formatMoney(vehicleSummary.buyer_net_receipts) : '—' },
          { label: 'Buyer Receivable', value: vehicleSummary ? formatMoney(vehicleSummary.buyer_receivable) : '—' },
        ]
        : routeKey === 'Collections'
          ? [
            { label: 'Buyer Receipts', value: vehicleSummary ? formatMoney(vehicleSummary.buyer_receipts_received) : '—' },
            { label: 'Receipt Count', value: vehicleSummary ? vehicleSummary.buyer_receipt_count.toLocaleString('en-IN') : '—' },
            { label: 'Buyer Receivable', value: vehicleSummary ? formatMoney(vehicleSummary.buyer_receivable) : '—' },
            { label: 'Refunds Paid', value: vehicleSummary ? formatMoney(vehicleSummary.buyer_refunds_paid) : '—' },
          ]
          : routeKey === 'Sale Corrections & Refunds'
            ? [
              { label: 'Corrected Sales', value: vehicleSummary ? vehicleSummary.corrected_sale_count.toLocaleString('en-IN') : '—' },
              { label: 'Corrections', value: vehicleSummary ? vehicleSummary.sale_correction_count.toLocaleString('en-IN') : '—' },
              { label: 'Refund Obligation', value: vehicleSummary ? formatMoney(vehicleSummary.refund_obligation) : '—' },
              { label: 'Refunds Paid', value: vehicleSummary ? formatMoney(vehicleSummary.buyer_refunds_paid) : '—' },
            ]
            : routeKey === 'Running Capital'
              ? [
                { label: 'Actual Contributed', value: vehicleSummary?.running_capital_contributed !== null && vehicleSummary?.running_capital_contributed !== undefined ? formatMoney(vehicleSummary.running_capital_contributed) : 'Unavailable' },
                { label: 'Actual Recovered', value: vehicleSummary?.running_capital_recovered !== null && vehicleSummary?.running_capital_recovered !== undefined ? formatMoney(vehicleSummary.running_capital_recovered) : 'Unavailable' },
                { label: 'Outstanding', value: vehicleSummary?.running_capital_outstanding !== null && vehicleSummary?.running_capital_outstanding !== undefined ? formatMoney(vehicleSummary.running_capital_outstanding) : 'Unavailable' },
              ]
            : [
              { label: 'Actual Contributed', value: '—' },
              { label: 'Actual Recovered', value: '—' },
              { label: 'Outstanding', value: '—' },
            ];
  const kpiModuleCode = isFundRoute ? INVESTMENT_MODULE : VEHICLE_MODULE;
  const kpiQuery = isFundRoute ? fundSummaryQuery : (routeKey === 'Stock / Investor' || routeKey === 'Sold Vehicles') ? stockSummaryQuery : operationalSummaryQuery;
  const kpiModulesOn = routeKey === 'Running Capital'
    ? moduleOn(VEHICLE_MODULE) && moduleOn(INVESTMENT_MODULE)
    : moduleOn(kpiModuleCode);
  const runningCapitalUnavailable = routeKey === 'Running Capital' && (
    !vehicleSummary || vehicleSummary.running_capital_contributed === null ||
    vehicleSummary.running_capital_recovered === null || vehicleSummary.running_capital_outstanding === null
  );
  const kpiStatus = moduleQuery.isLoading || kpiQuery.isLoading
    ? 'loading'
    : runningCapitalUnavailable || !canRead || !kpiModulesOn || kpiQuery.isError || !kpiQuery.data
      ? 'unavailable'
      : 'ready';

  return (
    <div className="flex flex-col gap-2.5 sm:gap-3 animate-in fade-in duration-150">
      {!isLedgerRoute && (
        <>
          <div className="border-b border-[#f2ebe5] pb-2 dark:border-zinc-800">
            <h1 className="text-lg font-extrabold tracking-tight text-gray-950 dark:text-white sm:text-xl">{headerCopy[routeKey].title}</h1>
            <p className="mt-0.5 text-[11px] font-medium text-gray-500 dark:text-gray-400">{headerCopy[routeKey].subtitle}</p>
          </div>

          <PageKpiRow items={kpiItems} status={kpiStatus} />
        </>
      )}

      {!canRead && <Notice tone="error">A single authorized Company and Accountant/Owner/Media read role are required to load this workspace.</Notice>}
      {currentCompany?.branches_truncated && branchQuery.isLoading && <Notice>Loading your authorized Branch list…</Notice>}
      {currentCompany?.branches_truncated && branchQuery.error && <Notice tone="error">{errorText(branchQuery.error)}</Notice>}
      {pageError && <Notice tone="error">{errorText(pageError)}</Notice>}
      {message && (
        <div
          role="status"
          className="fixed right-4 top-4 z-50 flex max-w-xs items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/95 px-3 py-2 text-[11px] font-semibold text-emerald-800 shadow-lg backdrop-blur-sm dark:border-emerald-800 dark:bg-emerald-950/90 dark:text-emerald-200"
        >
          <span className="min-w-0 flex-1 leading-snug">{message}</span>
          <button
            type="button"
            onClick={() => setMessage(null)}
            aria-label="Dismiss notification"
            className="shrink-0 text-emerald-700 hover:text-emerald-950 dark:text-emerald-300 cursor-pointer"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {soldEditWarning && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4 backdrop-blur-[1px]"
          role="presentation"
          onClick={() => setSoldEditWarning(null)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Sold vehicle edit warning"
            onClick={(event) => event.stopPropagation()}
            className="w-full max-w-md rounded-2xl border border-red-200 bg-white p-5 shadow-2xl dark:border-red-900 dark:bg-zinc-900"
          >
            <h2 className="text-sm font-extrabold text-red-700 dark:text-red-400">
              {soldEditWarning.kind === 'expense' ? 'Adding Expense on a Sold Vehicle' : 'Warning: Editing a Sold Vehicle'}
            </h2>
            <p className="mt-2 text-xs leading-relaxed text-gray-700 dark:text-gray-300">
              {soldEditWarning.kind === 'expense'
                ? 'This vehicle is already marked as Sold. Pre-settlement expenses automatically recalculate capital recovery and Profit/Loss confirmation. If the deal is already settled (Profit paid, Loss offset, or Investor responsibility ended), choose Post-Settlement Company Only so Company P&L records the expense without reopening Investor obligations.'
                : 'This vehicle is already marked as Sold. Editing its details, purchase cost, or Investor Fund allocation will automatically recalculate financial totals and mark any confirmed profit/loss result for re-review.'}
            </p>
            <div className="mt-4 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setSoldEditWarning(null)}
                className="h-9 rounded-lg border border-[#e2d8ce] px-3.5 text-xs font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-300 dark:hover:bg-zinc-800 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={soldCountdown > 0}
                onClick={() => {
                  const target = soldEditWarning;
                  setSoldEditWarning(null);
                  startForm(target.kind, target.targetId);
                }}
                className="h-9 rounded-lg bg-red-600 px-4 text-xs font-bold text-white hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
              >
                {soldCountdown > 0 ? `Confirm (${soldCountdown}s)` : 'Confirm Edit'}
              </button>
            </div>
          </div>
        </div>
      )}

      {formAction && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/45 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
          onClick={closeForm}
        >
          <form
            role="dialog"
            aria-modal="true"
            aria-label={formTitle(formAction.kind)}
            onClick={(event) => event.stopPropagation()}
            onSubmit={(event) => { event.preventDefault(); mutation.mutate({ action: formAction, values: formValues }); }}
            className="my-auto max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-2xl border border-[#e2d8ce] bg-white p-4 shadow-2xl dark:border-zinc-700 dark:bg-zinc-900 sm:p-5"
          >
          <div className="mb-3 flex items-start justify-between gap-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">{formTitle(formAction.kind)}</h2>
                {formAction.kind === 'expense' && selectedVehicle && (
                  <>
                    <span className="rounded-md bg-gray-100 px-2 py-0.5 text-[10px] font-extrabold text-gray-800 dark:bg-zinc-800 dark:text-gray-200">
                      {selectedVehicle.registration}
                    </span>
                    <span className={`rounded-md px-2 py-0.5 text-[10px] font-extrabold ${
                      selectedVehicle.is_sold
                        ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300'
                        : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300'
                    }`}>
                      {selectedVehicle.is_sold ? 'SOLD' : 'IN STOCK'}
                    </span>
                  </>
                )}
              </div>
              <p className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">{formHelp(formAction.kind)}</p>
            </div>
            <button type="button" aria-label="Close form" onClick={closeForm} className="rounded-full p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800"><X className="h-4 w-4" /></button>
          </div>
          {mutation.error && <Notice tone="error">{errorText(mutation.error)}</Notice>}
          {formAction && ['vehicle', 'purchase', 'vehicleEdit', 'purchaseCorrection'].includes(formAction.kind) && isFutureDateTime(formValues.purchased_at) && (
            <Notice tone="warning">
              Purchase date is set in the future ({displayDateTime(formValues.purchased_at)}). Click Confirm & Save if you want to save this date anyway.
            </Notice>
          )}
          {formAction.kind === 'saleReverse' && (() => {
            const targetSale = saleDetailQuery.data ?? sales.find((item) => item.id === formAction.targetId) ?? null;
            if (!targetSale) return null;
            const netCents = moneyCents(targetSale.net_received);
            const feeCents = (() => {
              try { return formValues.cancellation_fee?.trim() ? moneyCents(formValues.cancellation_fee.trim()) : 0n; } catch { return 0n; }
            })();
            const refundCents = netCents > feeCents ? netCents - feeCents : 0n;
            const hasCollected = netCents > 0n;
            return (
              <Notice tone="warning">
                Returning <strong>{targetSale.vehicle_registration}</strong> to <strong>Unsold</strong> reverses Sale price{' '}
                <strong>{formatMoney(targetSale.sale_price)}</strong>
                {targetSale.has_confirmed_result ? ' and reverses open confirmed Company Share/Loss & Capital Recovery' : ''}.{' '}
                {hasCollected
                  ? `Net collected ${formatMoney(targetSale.net_received)}${feeCents > 0n ? ` − cancellation fee ${formatMoney(moneyFromCents(feeCents))} = Buyer refund ${formatMoney(moneyFromCents(refundCents))}` : ' will be refunded from the selected Cash/Bank account'}.`
                  : 'No Buyer payments were collected, so no Cash/Bank refund is needed.'}
              </Notice>
            );
          })()}
          {formAction.kind === 'fundCreditEdit' && (() => {
            const targetCredit = fundCreditsQuery.data?.results.find((item) => item.id === formAction.targetId);
            if (!targetCredit) return null;
            const committed = targetCredit.committed_amount ?? '0.00';
            if (targetCredit.has_allocations || moneyCents(committed) > 0n) {
              return (
                <Notice tone="warning">
                  Used / committed principal on this credit: {formatMoney(committed)}. Cancel / Void Entry is disabled because this credit has Vehicle or Principal Return history; the edited Amount cannot go below {formatMoney(committed)}.
                </Notice>
              );
            }
            return null;
          })()}
          {formAction.kind === 'expenseRefund' && refundHasExcess && categoriesQuery.isLoading && (
            <Notice>Loading Company Income categories…</Notice>
          )}
          {formAction.kind === 'expenseRefund' && refundHasExcess && categoriesQuery.error && (
            <div className="flex flex-wrap items-center gap-2">
              <Notice tone="error">Could not load Company Income categories. Retry before saving.</Notice>
              <button type="button" onClick={() => categoriesQuery.refetch()} className="h-8 rounded-lg border border-[#e2d8ce] px-2.5 text-[11px] font-semibold dark:border-zinc-700">Retry</button>
            </div>
          )}
          {formAction.kind === 'expenseRefund' && refundHasExcess && !categoriesQuery.isLoading && !categoriesQuery.error && incomeCategories.length === 0 && (
            <Notice tone="error">Create an active Company Income category before recording the excess as Income.</Notice>
          )}
          {formAction.kind === 'expense' && selectedVehicle ? (
            <div className="space-y-3">
              {selectedVehicle.is_sold && isSoldVehicleSettled && (
                <Notice tone="info">
                  This Sold vehicle has settled obligations (Profit paid, Loss offset, or Investor responsibility ended). Funding mode defaulted to <strong>Post-Settlement · Company Only</strong> so Company P&amp;L captures the cost without altering Investor Profit/Result.
                </Notice>
              )}
              {/* Shared Investor, Funding Mode & Date defaults */}
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {companyAccountant && (
                  <label className="flex min-w-0 flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                    <span>Funding source</span>
                    <select
                      value={formValues.funding_mode ?? 'FUND_FIRST'}
                      onChange={(event) => {
                        const mode = event.target.value;
                        expenseModeTouchedRef.current = true;
                        setFormValues((previous) => ({
                          ...previous,
                          funding_mode: mode,
                          ...(mode === 'COMPANY_ONLY' || mode === 'POST_SETTLEMENT'
                            ? { investor_id: '' }
                            : { investor_id: previous.investor_id || allowedInvestorId || '' }),
                        }));
                      }}
                      className="h-10 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                    >
                      <option value="FUND_FIRST">Investor Fund first (Default)</option>
                      <option value="COMPANY_ONLY">Company Running Capital only</option>
                      {selectedVehicle.is_sold && (
                        <option value="POST_SETTLEMENT">Post-Settlement · Company Only</option>
                      )}
                    </select>
                  </label>
                )}
                {companyAccountant && investmentOn && formValues.funding_mode !== 'COMPANY_ONLY' && formValues.funding_mode !== 'POST_SETTLEMENT' && (
                  <label className="flex min-w-0 flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                    <span>Investor</span>
                    <select
                      value={formValues.investor_id ?? ''}
                      onChange={(event) => {
                        const val = event.target.value;
                        setFormValues((previous) => ({ ...previous, investor_id: val }));
                      }}
                      className="h-10 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                    >
                      <option value="">Select…</option>
                      {visibleInvestors.map((investor) => (
                        <option key={investor.id} value={investor.id}>{investor.name}</option>
                      ))}
                    </select>
                    <span className={`font-medium leading-4 ${positionInvestorOverdraft && formValues.investor_id === positionInvestorId ? 'text-amber-700 dark:text-amber-300' : 'text-gray-400'}`}>
                      {formValues.investor_id && formValues.investor_id === positionInvestorId && positionInvestorSummaryQuery.data
                        ? positionInvestorOverdraft
                          ? `Investor Overdraft: -${formatMoney(positionInvestorOverdraft)} (charges add to Company Capital Overdraft).`
                          : `Available Investor Fund: ${formatMoney(positionInvestorSummaryQuery.data.available_amount)}.`
                        : 'Available Investor Fund is used first; Company Running Capital covers the balance.'}
                    </span>
                  </label>
                )}
                <label className="flex min-w-0 flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                  <span>Effective date and time</span>
                  <input
                    type="datetime-local"
                    value={formValues.effective_at ?? ''}
                    onChange={(event) => {
                      const val = event.target.value;
                      setFormValues((previous) => ({ ...previous, effective_at: val }));
                    }}
                    className="h-10 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                  />
                </label>
              </div>

              {/* Sold vehicle profit impact preview */}
              {selectedVehicle.is_sold && financialPositionQuery.data && expenseGrandTotalCents > 0n && (() => {
                const currentNetStr = financialPositionQuery.data.calculated_result ?? financialPositionQuery.data.confirmed_result?.result_amount ?? '0.00';
                const currentNetCents = (() => { try { return moneyCents(currentNetStr); } catch { return 0n; } })();
                const projectedNetCents = currentNetCents - expenseGrandTotalCents;
                return (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-1.5 text-[11px] text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
                    {formValues.funding_mode === 'POST_SETTLEMENT' ? (
                      <span>
                        <strong>Post-Settlement Company Only:</strong> {formatMoney(moneyFromCents(expenseGrandTotalCents))} posts to Company P&amp;L; Investor Profit stays unchanged.
                      </span>
                    ) : (
                      <span>
                        <strong>Sold Vehicle Impact:</strong> Net Result {formatMoney(moneyFromCents(currentNetCents))} → <strong>{formatMoney(moneyFromCents(projectedNetCents))}</strong> after this expense.
                      </span>
                    )}
                  </div>
                );
              })()}

              {/* Expense line items */}
              <div className="space-y-1.5">
                {expenseDraftRows.some((r) => r.mode !== 'inventory' && !r.inventory.productId) && (
                  <div className="hidden px-2.5 text-[10px] font-extrabold uppercase tracking-wide text-gray-400 sm:grid sm:grid-cols-[24px_124px_minmax(140px,1fr)_minmax(140px,1.2fr)_56px] sm:items-center sm:gap-2">
                    <span>#</span>
                    <span>Amount *</span>
                    <span>Category</span>
                    <span>Description</span>
                    <span className="text-right">Row</span>
                  </div>
                )}
                {expenseDraftRows.map((row, idx) => {
                  const isInvRow = row.mode === 'inventory' || Boolean(row.inventory.productId);
                  const rowCalc = expenseRowCalcs[idx];
                  const updateRow = (updater: (prev: ExpenseDraftRow) => ExpenseDraftRow) => {
                    setExpenseDraftRows((prevRows) =>
                      prevRows.map((item) => (item.localId === row.localId ? updater(item) : item)),
                    );
                  };
                  const handleQuickEnter = (event: React.KeyboardEvent<HTMLInputElement>) => {
                    if (event.key !== 'Enter') return;
                    event.preventDefault();
                    if (!mutation.isPending && expenseDraftRows.length < 50) {
                      appendExpenseRow('manual');
                    }
                  };

                  if (!isInvRow) {
                    return (
                      <div
                        key={row.localId}
                        className="grid grid-cols-1 gap-2 rounded-xl border border-[#e2d8ce] bg-[#faf7f4]/60 px-2.5 py-2 dark:border-zinc-700 dark:bg-zinc-950/40 sm:grid-cols-[24px_124px_minmax(140px,1fr)_minmax(140px,1.2fr)_56px] sm:items-center"
                      >
                        <div className="flex items-center justify-between sm:justify-start">
                          <span className="text-[11px] font-extrabold tabular-nums text-gray-500 dark:text-gray-400">
                            {idx + 1}
                          </span>
                          <div className="flex items-center gap-1 sm:hidden">
                            <button
                              type="button"
                              onClick={() => updateRow((r) => ({ ...r, mode: 'inventory', amount: '', supplier_id: '' }))}
                              className="rounded border border-[#e2d8ce] bg-white px-2 py-0.5 text-[10px] font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200"
                            >
                              Inventory Part
                            </button>
                            {expenseDraftRows.length > 1 && (
                              <button
                                type="button"
                                aria-label={`Remove item ${idx + 1}`}
                                onClick={() => setExpenseDraftRows((prev) => prev.filter((item) => item.localId !== row.localId))}
                                className="rounded border border-[#e2d8ce] px-2 py-0.5 text-[10px] font-bold text-red-600 dark:border-zinc-700 dark:text-red-400"
                              >
                                Remove
                              </button>
                            )}
                          </div>
                        </div>
                        <label className="flex min-w-0 flex-col gap-0.5 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                          <span className="sm:sr-only">{idx === 0 ? 'Total vehicle expense *' : 'Expense amount *'}</span>
                          <input
                            ref={(el) => {
                              if (el && lastAddedExpenseRowIdRef.current === row.localId) {
                                lastAddedExpenseRowIdRef.current = null;
                                el.focus();
                              }
                            }}
                            required
                            type="text"
                            inputMode="decimal"
                            placeholder="0.00"
                            value={row.amount}
                            onKeyDown={handleQuickEnter}
                            onChange={(event) => {
                              const val = event.target.value;
                              updateRow((r) => ({ ...r, amount: val }));
                            }}
                            className="h-9 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-bold tabular-nums text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                          />
                        </label>
                        <div className="min-w-0">
                          {currentCompany && user && (
                            <SmartCategorySelect
                              companyId={currentCompany.id}
                              userId={user.id}
                              kind="VEHICLE_EXPENSE"
                              label=""
                              categories={allCategories}
                              canManage={companyAccountant && moduleOn(ACCOUNTING_MODULE)}
                              disabled={mutation.isPending}
                              value={row.category_id}
                              onChange={(categoryId, categoryLabel) => {
                                updateRow((r) => ({
                                  ...r,
                                  category_id: categoryId,
                                  ...(categoryLabel && !r.description ? { description: categoryLabel } : {}),
                                }));
                              }}
                              placeholder="Category (optional)..."
                            />
                          )}
                        </div>
                        <label className="flex min-w-0 flex-col gap-0.5 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                          <span className="sm:sr-only">{idx === 0 ? 'Expense description (optional)' : 'Description (optional)'}</span>
                          <input
                            type="text"
                            maxLength={500}
                            placeholder="Description (optional)..."
                            value={row.description}
                            onKeyDown={handleQuickEnter}
                            onChange={(event) => {
                              const val = event.target.value;
                              updateRow((r) => ({ ...r, description: val }));
                            }}
                            className="h-9 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                          />
                        </label>
                        {currentCompany && user && (
                          <div className="col-span-full mt-1">
                            <SupplierSelectField
                              userId={user.id}
                              companyId={currentCompany.id}
                              branchId={selectedVehicle.branch_id}
                              value={row.supplier_id}
                              onChange={(supId) => updateRow((r) => ({ ...r, supplier_id: supId }))}
                              disabled={mutation.isPending}
                            />
                          </div>
                        )}
                        <div className="hidden items-center justify-end gap-1 sm:flex">
                          <button
                            type="button"
                            title="Attach inventory part"
                            aria-label={`Switch item ${idx + 1} to Inventory Part`}
                            onClick={() => updateRow((r) => ({ ...r, mode: 'inventory', amount: '', supplier_id: '' }))}
                            className="inline-flex h-8 items-center rounded-md border border-[#e2d8ce] bg-white px-1.5 text-[10px] font-bold text-gray-600 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-300 cursor-pointer"
                          >
                            Part
                          </button>
                          {expenseDraftRows.length > 1 && (
                            <button
                              type="button"
                              aria-label={`Remove item ${idx + 1}`}
                              onClick={() => setExpenseDraftRows((prev) => prev.filter((item) => item.localId !== row.localId))}
                              className="inline-flex h-8 w-6 items-center justify-center rounded-md border border-[#e2d8ce] text-[11px] font-bold text-red-600 hover:bg-red-50 dark:border-zinc-700 dark:text-red-400 dark:hover:bg-red-950/30 cursor-pointer"
                            >
                              ×
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  }

                  return (
                    <div
                      key={row.localId}
                      className="rounded-xl border border-[#e2d8ce] bg-[#faf7f4]/60 p-3 dark:border-zinc-700 dark:bg-zinc-950/40"
                    >
                      <div className="mb-2 flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] font-extrabold text-gray-700 dark:text-gray-200">
                            Item #{idx + 1}
                          </span>
                          <div className="inline-flex rounded-lg border border-[#e2d8ce] bg-white p-0.5 text-[10px] font-bold dark:border-zinc-700 dark:bg-zinc-900">
                            <button
                              type="button"
                              onClick={() => updateRow((r) => ({ ...r, mode: 'manual', inventory: EMPTY_INVENTORY_ATTACHMENT }))}
                              className="rounded-md px-2 py-0.5 text-gray-600 dark:text-gray-300"
                            >
                              Manual Expense
                            </button>
                            <button
                              type="button"
                              onClick={() => updateRow((r) => ({ ...r, mode: 'inventory', amount: '', supplier_id: '' }))}
                              className="rounded-md bg-[#18181b] px-2 py-0.5 text-white dark:bg-white dark:text-black"
                            >
                              Inventory Part
                            </button>
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          {rowCalc?.totalStr && (
                            <span className="text-xs font-extrabold tabular-nums text-gray-900 dark:text-white">
                              {formatMoney(rowCalc.totalStr)}
                            </span>
                          )}
                          {expenseDraftRows.length > 1 && (
                            <button
                              type="button"
                              aria-label={`Remove item ${idx + 1}`}
                              onClick={() => setExpenseDraftRows((prev) => prev.filter((item) => item.localId !== row.localId))}
                              className="rounded-md border border-[#e2d8ce] px-2 py-0.5 text-[10px] font-bold text-red-600 hover:bg-red-50 dark:border-zinc-700 dark:text-red-400 dark:hover:bg-red-950/30"
                            >
                              Remove
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="mb-2">
                        <InventoryAttachmentSection
                          companyId={currentCompany?.id ?? ''}
                          userId={user?.id ?? ''}
                          branchId={selectedVehicle.branch_id}
                          value={row.inventory}
                          onChange={(nextInv) => updateRow((r) => ({
                            ...r,
                            mode: nextInv.productId ? 'inventory' : 'manual',
                            inventory: nextInv,
                          }))}
                          disabled={mutation.isPending}
                          idPrefix={`vehicle-expense-inv-${idx}`}
                        />
                      </div>

                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                        {currentCompany && user && (
                          <SmartCategorySelect
                            companyId={currentCompany.id}
                            userId={user.id}
                            kind="VEHICLE_EXPENSE"
                            label="Expense category (optional)"
                            categories={allCategories}
                            canManage={companyAccountant && moduleOn(ACCOUNTING_MODULE)}
                            disabled={mutation.isPending}
                            value={row.category_id}
                            onChange={(categoryId, categoryLabel) => {
                              updateRow((r) => ({
                                ...r,
                                category_id: categoryId,
                                ...(categoryLabel && !r.description ? { description: categoryLabel } : {}),
                              }));
                            }}
                            placeholder="Search or add expense category..."
                          />
                        )}
                        <label className="flex min-w-0 flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                          <span>{idx === 0 ? 'Expense description (optional)' : 'Description (optional)'}</span>
                          <input
                            type="text"
                            maxLength={500}
                            value={row.description}
                            onChange={(event) => {
                              const val = event.target.value;
                              updateRow((r) => ({ ...r, description: val }));
                            }}
                            className="h-9 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                          />
                        </label>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Add more items & summary bar */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-dashed border-[#d9cec2] bg-white px-3 py-2 dark:border-zinc-700 dark:bg-zinc-900">
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={mutation.isPending || expenseDraftRows.length >= 50}
                    onClick={() => appendExpenseRow('manual')}
                    className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-[11px] font-bold text-gray-800 hover:bg-gray-50 disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-200 cursor-pointer"
                  >
                    <Plus className="h-3.5 w-3.5" /> Add Expense
                  </button>
                  <button
                    type="button"
                    disabled={mutation.isPending || expenseDraftRows.length >= 50}
                    onClick={() => appendExpenseRow('inventory')}
                    className="inline-flex h-8 items-center gap-1 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-[11px] font-bold text-gray-800 hover:bg-gray-50 disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-200 cursor-pointer"
                  >
                    <Plus className="h-3.5 w-3.5" /> Add Inventory Part
                  </button>
                  <span className="hidden text-[10px] font-medium text-gray-400 sm:inline">
                    Enter in row adds next item
                  </span>
                </div>
                <div className="text-xs font-extrabold tabular-nums text-gray-900 dark:text-white">
                  {expenseDraftRows.length} {expenseDraftRows.length === 1 ? 'item' : 'items'} · Total {formatMoney(moneyFromCents(expenseGrandTotalCents))}
                </div>
              </div>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {formAction.kind === 'expenseRefund' && refundHasExcess && currentCompany && user && (
                  <SmartCategorySelect
                    companyId={currentCompany.id}
                    userId={user.id}
                    kind="INCOME"
                    label="New Company Income category"
                    required
                    allowClear={false}
                    categories={allCategories}
                    canManage={companyAccountant && moduleOn(ACCOUNTING_MODULE)}
                    disabled={mutation.isPending}
                    value={formValues.excess_income_category_id ?? ''}
                    onChange={(categoryId) => {
                      setFormValues((previous) => ({
                        ...previous,
                        excess_income_category_id: categoryId,
                      }));
                    }}
                    placeholder="Search or add Income category..."
                  />
                )}
                {formAction.kind === 'expenseCorrection' && currentCompany && user && (
                  <SmartCategorySelect
                    companyId={currentCompany.id}
                    userId={user.id}
                    kind="VEHICLE_EXPENSE"
                    label="Expense category (optional)"
                    required={false}
                    allowClear
                    categories={allCategories}
                    canManage={companyAccountant && moduleOn(ACCOUNTING_MODULE)}
                    disabled={mutation.isPending}
                    value={formValues.category_id ?? ''}
                    onChange={(categoryId) => {
                      setFormValues((previous) => ({
                        ...previous,
                        category_id: categoryId,
                      }));
                    }}
                    placeholder="Uncategorized or search…"
                  />
                )}
                {formFields
                  .filter((field) => !(formAction.kind === 'expenseRefund' && refundHasExcess && field.key === 'excess_income_category_id'))
                  .filter((field) => !(formAction.kind === 'expenseCorrection' && field.key === 'category_id'))
                  .map((field) => (
                  <label key={field.key} className="flex min-w-0 flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                    <span>{field.label}{field.required ? ' *' : ''}</span>
                    {field.type === 'checkbox' ? (
                      <span className="inline-flex h-10 items-center gap-2 rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs font-semibold text-gray-900 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white cursor-pointer">
                        <input
                          type="checkbox"
                          checked={formValues[field.key] !== 'false'}
                          onChange={(event) => {
                            const checked = event.target.checked;
                            setFormValues((previous) => ({
                              ...previous,
                              [field.key]: checked ? 'true' : 'false',
                              ...(field.key === 'is_handed_over' && !checked ? { handover_at: '' } : {}),
                              ...(field.key === 'is_handed_over' && checked && !previous.handover_at ? { handover_at: previous.sold_at || localDateTime() } : {}),
                            }));
                          }}
                          className="h-4 w-4 rounded border-gray-300 accent-[var(--theme-primary)]"
                        />
                        <span>
                          {field.key === 'is_handed_over'
                            ? (formValues[field.key] !== 'false' ? 'Handed Over' : 'Not Handed Over')
                            : field.label}
                        </span>
                      </span>
                    ) : field.type === 'select' ? (
                      <select
                        required={field.required}
                        value={formValues[field.key] ?? ''}
                        onChange={(event) => {
                          const nextValue = event.target.value;
                          setFormValues((previous) => {
                            const updated = { ...previous, [field.key]: nextValue };
                            if (
                              field.key === 'investor_id' &&
                              ['vehicle', 'purchase', 'vehicleEdit', 'purchaseCorrection'].includes(formAction.kind)
                            ) {
                              if (!nextValue) {
                                updated.investor_fund_amount = '';
                              }
                            }
                            return updated;
                          });
                        }}
                        className="h-10 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                      >
                        {field.key !== 'mode' && <option value="">{field.emptyLabel ?? 'Select…'}</option>}
                        {(field.options ?? []).map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                      </select>
                    ) : (
                      <input
                        required={field.required}
                        type={field.type === 'money' ? 'text' : field.type === 'datetime' ? 'datetime-local' : 'text'}
                        inputMode={field.type === 'money' ? 'decimal' : undefined}
                        maxLength={field.type === 'text' ? 500 : undefined}
                        placeholder={field.placeholder}
                        value={formValues[field.key] ?? ''}
                        onChange={(event) => {
                          const nextValue = field.key === 'registration' ? event.target.value.toUpperCase() : event.target.value;
                          setFormValues((previous) => ({ ...previous, [field.key]: nextValue }));
                        }}
                        className={`h-10 min-w-0 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white${field.key === 'registration' ? ' uppercase' : ''}`}
                      />
                    )}
                    {field.help && <span className="font-medium leading-4 text-gray-400">{field.help}</span>}
                  </label>
                ))}
              </div>
            </>
          )}
          {formAction.kind === 'expenseRefund' && refundHasExcess && refundExcessAmount && (
            <p role="status" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
              Excess {formatMoney(refundExcessAmount)} will be recorded as a new Company Income entry with its own category and note. The actual refund remains one Cash/Bank receipt.
            </p>
          )}
          {(formAction.kind === 'vehicle' || formAction.kind === 'vehicleEdit' || formAction.kind === 'purchase') && (
            <VehicleImageUploadField
              existingImageUrl={formAction.kind === 'vehicleEdit' || formAction.kind === 'purchase' ? selectedVehicle?.image_url : null}
              value={vehicleImageFile}
              removeExisting={removeVehicleImage}
              onChange={(file, shouldRemove) => {
                setVehicleImageFile(file);
                setRemoveVehicleImage(Boolean(shouldRemove));
              }}
              disabled={mutation.isPending}
            />
          )}
          {(() => {
            if (!['vehicle', 'purchase', 'purchasePayment'].includes(formAction.kind)) return null;
            if (formAction.kind === 'purchasePayment' && purchase) {
              const alreadyFunded = moneyCents(purchase.investor_fund_amount) + moneyCents(purchase.running_capital_amount);
              const unfundedCents = moneyCents(purchase.purchase_cost) - alreadyFunded;
              let payNowCents: bigint;
              try { payNowCents = moneyCents(formValues.amount || '0.00'); } catch { payNowCents = 0n; }
              const netPaidAfter = moneyCents(purchase.seller_paid) + payNowCents;
              const neededFundingCents = netPaidAfter > alreadyFunded ? netPaidAfter - alreadyFunded : 0n;
              const suggestedAmt = moneyFromCents(neededFundingCents > 0n ? neededFundingCents : (unfundedCents > 0n ? unfundedCents : 0n));
              const payments = purchase.payments ?? [];
              return (
                <div className="mt-2 space-y-2">
                  <div className="rounded-lg border border-[#e2d8ce] bg-[#faf8f6] p-2.5 dark:border-zinc-700 dark:bg-zinc-900">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="grid grid-cols-3 gap-3 text-[11px] tabular-nums">
                        <div>
                          <div className="text-[9px] font-bold uppercase text-gray-400">Purchase Cost</div>
                          <div className="font-extrabold text-gray-900 dark:text-white">{formatMoney(purchase.purchase_cost)}</div>
                        </div>
                        <div>
                          <div className="text-[9px] font-bold uppercase text-gray-400">Paid So Far</div>
                          <div className="font-extrabold text-emerald-700 dark:text-emerald-400">{formatMoney(purchase.seller_paid)}</div>
                        </div>
                        <div>
                          <div className="text-[9px] font-bold uppercase text-gray-400">Remaining Due</div>
                          <div className="font-extrabold text-amber-700 dark:text-amber-300">{formatMoney(purchase.seller_payable)}</div>
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {moneyCents(purchase.seller_payable) > 0n && (
                          <button
                            type="button"
                            onClick={() => setFormValues((prev) => ({ ...prev, amount: purchase.seller_payable }))}
                            className="h-7 rounded border border-[#e2d8ce] bg-white px-2 text-[10px] font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-200 cursor-pointer"
                          >
                            Fill Remaining ({formatMoney(purchase.seller_payable)})
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setSellerReceiptOpen(true)}
                          className="inline-flex h-7 items-center gap-1 rounded border border-[#e2d8ce] bg-white px-2 text-[10px] font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-200 cursor-pointer"
                        >
                          <ReceiptText className="h-3 w-3" /> Purchase Bill
                        </button>
                      </div>
                    </div>
                    {payments.length > 0 && (
                      <div className="mt-2 border-t border-[#ece4dc] pt-1.5 dark:border-zinc-800">
                        <div className="mb-1 text-[9px] font-extrabold uppercase tracking-wide text-gray-400">
                          Previous Seller Payments ({payments.length})
                        </div>
                        <div className="max-h-24 space-y-0.5 overflow-y-auto text-[10px] tabular-nums">
                          {payments.map((p, idx) => (
                            <div key={p.id} className="flex items-center justify-between gap-2 text-gray-600 dark:text-gray-300">
                              <span className="truncate">
                                #{idx + 1} · {displayDateTime(p.effective_at)} · {p.reference || 'Seller payment'}
                              </span>
                              <span className="shrink-0 font-bold text-gray-900 dark:text-white">{formatMoney(p.amount)}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                  {unfundedCents > 0n && companyAccountant && (
                    <div role="status" className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span>
                          Unfunded Seller Due: <strong>{formatMoney(moneyFromCents(unfundedCents))}</strong> — choose full or split below:
                        </span>
                        <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                          {purchase.investor_id && (
                            <button
                              type="button"
                              onClick={() => setFormValues((prev) => ({
                                ...prev,
                                amount: payNowCents > 0n ? prev.amount : suggestedAmt,
                                investor_fund_amount: suggestedAmt,
                                running_capital_amount: '0.00',
                              }))}
                              className={`rounded-md border px-2.5 py-1 font-extrabold cursor-pointer ${
                                (() => { try { return moneyCents(formValues.investor_fund_amount || '0') > 0n && moneyCents(formValues.running_capital_amount || '0') === 0n; } catch { return false; } })()
                                  ? 'border-[#18181b] bg-[#18181b] text-white dark:border-white dark:bg-white dark:text-black'
                                  : 'border-amber-300 bg-white text-amber-950 hover:bg-amber-100 dark:border-amber-700 dark:bg-zinc-900 dark:text-amber-200'
                              }`}
                            >
                              Pay from Investor Fund
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => setFormValues((prev) => ({
                              ...prev,
                              amount: payNowCents > 0n ? prev.amount : suggestedAmt,
                              investor_fund_amount: '0.00',
                              running_capital_amount: suggestedAmt,
                            }))}
                            className={`rounded-md border px-2.5 py-1 font-extrabold cursor-pointer ${
                              (() => { try { return moneyCents(formValues.running_capital_amount || '0') > 0n && moneyCents(formValues.investor_fund_amount || '0') === 0n; } catch { return false; } })()
                                ? 'border-[#18181b] bg-[#18181b] text-white dark:border-white dark:bg-white dark:text-black'
                                : 'border-amber-300 bg-white text-amber-950 hover:bg-amber-100 dark:border-amber-700 dark:bg-zinc-900 dark:text-amber-200'
                            }`}
                          >
                            Pay from Running Capital
                          </button>
                        </div>
                      </div>
                      <div className="grid grid-cols-1 gap-2 border-t border-amber-200/70 pt-2 dark:border-amber-800/60 sm:grid-cols-2">
                        {investmentOn && (
                          <label className="flex flex-col gap-1 text-[10px] font-bold text-amber-900 dark:text-amber-200">
                            <span>Investor Fund allocation</span>
                            <input
                              type="text"
                              inputMode="decimal"
                              placeholder="0.00"
                              value={formValues.investor_fund_amount ?? ''}
                              onChange={(event) => setFormValues((prev) => ({ ...prev, investor_fund_amount: event.target.value }))}
                              className="h-8 rounded-md border border-amber-300 bg-white px-2 text-xs font-semibold tabular-nums text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-amber-700 dark:bg-zinc-950 dark:text-white"
                            />
                          </label>
                        )}
                        <label className="flex flex-col gap-1 text-[10px] font-bold text-amber-900 dark:text-amber-200">
                          <span>Running Capital allocation</span>
                          <input
                            type="text"
                            inputMode="decimal"
                            placeholder="0.00"
                            value={formValues.running_capital_amount ?? ''}
                            onChange={(event) => setFormValues((prev) => ({ ...prev, running_capital_amount: event.target.value }))}
                            className="h-8 rounded-md border border-amber-300 bg-white px-2 text-xs font-semibold tabular-nums text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-amber-700 dark:bg-zinc-950 dark:text-white"
                          />
                        </label>
                      </div>
                    </div>
                  )}
                </div>
              );
            }
            const costCents = (() => { try { return moneyCents(formValues.purchase_cost || '0.00'); } catch { return 0n; } })();
            const initPayCents = (() => { try { return moneyCents(formValues.initial_payment_amount || '0.00'); } catch { return 0n; } })();
            const invFundCents = (() => { try { return moneyCents(formValues.investor_fund_amount || '0.00'); } catch { return 0n; } })();
            const runCapCents = (() => { try { return moneyCents(formValues.running_capital_amount || '0.00'); } catch { return 0n; } })();
            const dueCents = costCents > (invFundCents + runCapCents) ? costCents - invFundCents - runCapCents : 0n;
            return (
              <div className="mt-2 space-y-1 text-[11px] text-gray-500 dark:text-gray-400">
                <p>Unpaid seller balances remain as <strong>Seller Due</strong> ({formatMoney(moneyFromCents(dueCents))}) without deducting Investor Fund or Running Capital until manually allocated.</p>
                {initPayCents > invFundCents + runCapCents && (
                  <p className="text-amber-700 dark:text-amber-300">Initial payment {formatMoney(moneyFromCents(initPayCents))} requires manual Investor Fund and/or Running Capital allocation covering at least {formatMoney(moneyFromCents(initPayCents))}.</p>
                )}
              </div>
            );
          })()}
          {formAction.kind === 'expense' && (() => {
            const selectedExpenseInvestor =
              formValues.funding_mode !== 'COMPANY_ONLY' &&
              formValues.funding_mode !== 'POST_SETTLEMENT' &&
              formValues.investor_id
                ? visibleInvestors.find((inv) => inv.id === formValues.investor_id) ??
                  investors.find((inv) => inv.id === formValues.investor_id) ??
                  null
                : null;
            const investorFundAccountId = selectedExpenseInvestor?.default_fund_account_id ?? '';
            const investorFundAccountLabel = selectedExpenseInvestor?.default_fund_account_label ?? '';
            const hasInvestorBank = Boolean(investorFundAccountId);
            const hasActiveAccounts = accounts.some((acc) => acc.is_active);
            const isPayNow = formValues.pay_now === '1';
            return (
            <div className="mt-2.5 space-y-2 rounded-xl border border-[#e2d8ce] bg-[#faf8f6] p-3 dark:border-zinc-700 dark:bg-zinc-900">
              {moduleOn(ACCOUNTING_MODULE) ? (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-[11px] font-medium text-gray-600 dark:text-gray-300">
                      {!isPayNow ? (
                        <span>Will be saved as <strong>Unpaid</strong>. You can pay later from any Cash / Bank account.</span>
                      ) : hasInvestorBank ? (
                        <span>
                          Auto-paying from Investor&apos;s bank: <strong>{investorFundAccountLabel || 'Fund Credit account'}</strong> (goes negative if balance is low).
                        </span>
                      ) : hasActiveAccounts ? (
                        <span>Auto-paying immediately. Select a Cash / Bank account below.</span>
                      ) : (
                        <span>Company Running Capital is calculated as the full amount minus Investor Fund.</span>
                      )}
                    </div>
                    <label className="inline-flex items-center gap-2 text-xs font-bold text-gray-800 dark:text-gray-200 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={!isPayNow}
                        disabled={mutation.isPending}
                        onChange={(event) => setFormValues((previous) => ({ ...previous, pay_now: event.target.checked ? '' : '1' }))}
                        className="h-4 w-4 rounded border-gray-300 accent-[var(--theme-primary)]"
                      />
                      <span>Save as Unpaid (pay later)</span>
                    </label>
                  </div>
                  {isPayNow && (!hasInvestorBank && hasActiveAccounts) && (
                    <div className="grid grid-cols-1 gap-2 pt-1 sm:grid-cols-2">
                      <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                        <span>Cash / Bank account *</span>
                        <select
                          required
                          disabled={mutation.isPending}
                          value={formValues.account_id ?? ''}
                          onChange={(event) => setFormValues((previous) => ({ ...previous, account_id: event.target.value }))}
                          className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                        >
                          <option value="">Select account</option>
                          {accounts.filter((acc) => acc.is_active).map((acc) => (
                            <option key={acc.id} value={acc.id}>{acc.label}</option>
                          ))}
                        </select>
                      </label>
                      <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
                        <span>Payment reference (bank ID / voucher)</span>
                        <input
                          type="text"
                          maxLength={120}
                          disabled={mutation.isPending}
                          placeholder="Direct payment"
                          value={formValues.pay_reference ?? ''}
                          onChange={(event) => setFormValues((previous) => ({ ...previous, pay_reference: event.target.value }))}
                          className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                        />
                      </label>
                    </div>
                  )}
                </>
              ) : (
                <p className="text-[11px] text-gray-500 dark:text-gray-400">Company Running Capital is calculated as the full amount minus Investor Fund. Each source must total the recorded cost.</p>
              )}
            </div>
            );
          })()}
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              {formAction?.kind === 'expense' && (
                <span className={`inline-flex items-center rounded-md px-2.5 py-1 text-[11px] font-bold tabular-nums ${
                  formValues.pay_now === '1'
                    ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300'
                    : 'bg-gray-100 text-gray-600 dark:bg-zinc-800 dark:text-gray-300'
                }`}>
                  {formValues.pay_now === '1'
                    ? `Pay Now · ${formatMoney(moneyFromCents(expenseGrandTotalCents))}`
                    : `Save as Unpaid · ${formatMoney(moneyFromCents(expenseGrandTotalCents))}`}
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
            <button type="button" onClick={closeForm} className="h-9 rounded-lg px-3 text-xs font-bold text-gray-600 hover:bg-gray-100 dark:text-gray-300 dark:hover:bg-zinc-800">Cancel</button>
            <button type="submit" disabled={mutation.isPending || !allModuleStatesLoaded || Boolean(refundDestinationBlocked) || hasAnyExpenseInvError || (isInventoryExpense && Boolean(expenseInvCalc.stockError))} className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-[#18181b] px-3.5 text-xs font-bold text-white disabled:cursor-wait disabled:opacity-60 dark:bg-white dark:text-black">
              {mutation.isPending ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : null}
              {mutation.isPending
                ? 'Saving…'
                : formAction?.kind === 'expense' && expenseDraftRows.length > 1
                  ? `Save All (${expenseDraftRows.length})`
                  : (formAction && ['vehicle', 'purchase', 'vehicleEdit', 'purchaseCorrection'].includes(formAction.kind) && isFutureDateTime(formValues.purchased_at))
                    ? 'Confirm & Save'
                    : 'Save'}
            </button>
            </div>
          </div>
          </form>
        </div>
      )}

      {sellerReceiptOpen && selectedVehicle && purchase && currentCompany && user && (
        <React.Suspense fallback={null}>
          <StockPurchaseBillModal
            companyId={currentCompany.id}
            companyName={currentCompany.name}
            userId={user.id}
            vehicle={selectedVehicle}
            purchase={purchase}
            canVehicleWrite={canPresentWriteActions && moduleOn('vehicle_management')}
            canAccountingWrite={canPresentWriteActions && moduleOn('accounting')}
            formatDate={displayDateTime}
            onClose={() => setSellerReceiptOpen(false)}
          />
        </React.Suspense>
      )}

      {workersVehicle && currentCompany && user && (
        <React.Suspense fallback={null}>
          <VehicleWorkModal companyId={currentCompany.id} userId={user.id} canWrite={canPresentWriteActions}
            initialVehicle={workersVehicle} onClose={() => setWorkersVehicle(null)} />
        </React.Suspense>
      )}

      {isLedgerRoute && currentCompany && user ? (
        <InvestorVehicleLedgerView
          userId={user.id}
          companyId={currentCompany.id}
          companyName={currentCompany.name}
          branches={branches}
          investors={investors}
          defaultBranchId={branchId}
          onOpenVehicleWorkspace={(vehicleId) => {
            if (onOpenVehicleWorkspace) {
              onOpenVehicleWorkspace(vehicleId);
            } else {
              setSelectedVehicleId(vehicleId);
            }
          }}
          onOverdraftRefill={(resultId, _remainingProfit, overdraftAmount) => {
            startForm('overdraftRefill', resultId);
            setFormValues((previous) => ({
              ...previous,
              amount: overdraftAmount,
              reason: 'Apply confirmed profit to Investor Fund overdraft',
              effective_at: localDateTime(),
            }));
          }}
          onRowAction={(row, action) => {
            const ctx = row.action_context ?? {};
            const str = (key: string) => (ctx[key] != null ? String(ctx[key]) : '');
            if (action.key === 'open_workspace') {
              const targetVehicleId = str('vehicle_id') || row.vehicle_id || '';
              if (targetVehicleId) {
                if (onOpenVehicleWorkspace) onOpenVehicleWorkspace(targetVehicleId);
                else setSelectedVehicleId(targetVehicleId);
              }
              return;
            }
            if (action.key === 'fund_credit_edit' || action.key === 'fund_credit_correct_investor' || action.key === 'fund_credit_reverse') {
              const creditId = str('credit_id') || row.source_id;
              if (action.key === 'fund_credit_edit') {
                setFormAction({ kind: 'fundCreditEdit', targetId: creditId });
                setFormValues({
                  amount: str('amount'),
                  reference: str('reference'),
                  account_id: str('account_id'),
                  effective_at: str('effective_at') ? istDateTimeLocal(str('effective_at')) : localDateTime(),
                  reason: '',
                });
              } else if (action.key === 'fund_credit_correct_investor') {
                setFormAction({ kind: 'fundCreditCorrection', targetId: creditId });
                setFormValues({
                  to_investor_id: str('investor_id'),
                  reason: '',
                });
              } else {
                const targetVehicleId = str('vehicle_id') || row.vehicle_id || '';
                if (onSelectRoute) onSelectRoute('Investor Fund');
                else if (targetVehicleId) setSelectedVehicleId(targetVehicleId);
              }
              return;
            }
            if (action.key === 'purchase_pay' || action.key === 'purchase_refund' || action.key === 'purchase_correct' || action.key === 'purchase_reverse') {
              const purchaseId = str('purchase_id') || row.source_id;
              const targetVehicleId = str('vehicle_id') || row.vehicle_id || '';
              if (targetVehicleId) setSelectedVehicleId(targetVehicleId);
              if (action.key === 'purchase_pay') {
                setFormAction({ kind: 'purchasePayment', targetId: purchaseId });
                setFormValues({
                  account_id: preferenceQuery.data?.account_id ?? '',
                  amount: str('seller_payable'),
                  reference: '',
                  effective_at: localDateTime(),
                });
              } else if (action.key === 'purchase_refund') {
                setFormAction({ kind: 'purchaseRefund', targetId: purchaseId });
                setFormValues({
                  account_id: preferenceQuery.data?.account_id ?? '',
                  amount: str('seller_paid'),
                  effective_at: localDateTime(),
                });
              } else if (action.key === 'purchase_correct') {
                setFormAction({ kind: 'purchaseCorrection', targetId: purchaseId });
                setFormValues({
                  purchase_cost: str('purchase_cost'),
                  seller_name: str('seller_name'),
                  seller_phone: str('seller_phone'),
                  investor_id: str('investor_id'),
                  investor_fund_amount: str('investor_fund_amount') || '0.00',
                  running_capital_amount: str('running_capital_amount') || '0.00',
                  purchased_at: str('purchased_at') ? istDateTimeLocal(str('purchased_at')) : localDateTime(),
                  reason: '',
                });
              } else {
                setFormAction({ kind: 'purchaseReverse', targetId: purchaseId });
                setFormValues({
                  account_id: preferenceQuery.data?.account_id ?? '',
                  reason: '',
                  effective_at: localDateTime(),
                  deactivate_vehicle: 'false',
                });
              }
              return;
            }
            if (action.key === 'expense_pay' || action.key === 'expense_refund' || action.key === 'expense_correct' || action.key === 'expense_reverse') {
              const expenseId = str('expense_id') || row.source_id;
              const targetVehicleId = str('vehicle_id') || row.vehicle_id || '';
              if (targetVehicleId) setSelectedVehicleId(targetVehicleId);
              if (action.key === 'expense_pay') {
                setFormAction({ kind: 'expensePayment', targetId: expenseId });
                setFormValues({
                  account_id: preferenceQuery.data?.account_id ?? '',
                  amount: str('payable'),
                  reference: '',
                  effective_at: localDateTime(),
                });
              } else if (action.key === 'expense_refund') {
                setFormAction({ kind: 'expenseRefund', targetId: expenseId });
                setFormValues({
                  account_id: preferenceQuery.data?.account_id ?? '',
                  amount: str('net_paid'),
                  effective_at: localDateTime(),
                });
              } else if (action.key === 'expense_correct') {
                setFormAction({ kind: 'expenseCorrection', targetId: expenseId });
                setFormValues({
                  amount: str('amount'),
                  description: str('description'),
                  category_id: str('category_id'),
                  investor_id: str('investor_id'),
                  funding_mode: ctx.company_only ? 'COMPANY_ONLY' : 'INVESTOR',
                  effective_at: str('effective_at') ? istDateTimeLocal(str('effective_at')) : localDateTime(),
                  reason: '',
                });
              } else {
                setFormAction({ kind: 'expenseReverse', targetId: expenseId });
                setFormValues({
                  account_id: preferenceQuery.data?.account_id ?? '',
                  reason: '',
                  effective_at: localDateTime(),
                });
              }
              return;
            }
            if (action.key === 'sale_receipt' || action.key === 'sale_refund' || action.key === 'sale_correct' || action.key === 'sale_reverse') {
              const saleId = str('sale_id') || row.source_id;
              const targetVehicleId = str('vehicle_id') || row.vehicle_id || '';
              if (targetVehicleId) setSelectedVehicleId(targetVehicleId);
              if (action.key === 'sale_receipt') {
                setFormAction({ kind: 'saleReceipt', targetId: saleId });
                setFormValues({
                  account_id: preferenceQuery.data?.account_id ?? '',
                  amount: str('receivable'),
                  reference: '',
                  effective_at: localDateTime(),
                });
              } else if (action.key === 'sale_refund') {
                setFormAction({ kind: 'saleRefund', targetId: saleId });
                setFormValues({
                  account_id: preferenceQuery.data?.account_id ?? '',
                  amount: str('refund_payable'),
                  effective_at: localDateTime(),
                  ...(Number(str('recovered_investor_principal') || '0') > 0 ? { investor_principal_amount: '0.00' } : {}),
                });
              } else if (action.key === 'sale_correct') {
                setFormAction({ kind: 'saleCorrection', targetId: saleId });
                setFormValues({
                  sale_price: str('sale_price'),
                  buyer_name: str('buyer_name'),
                  buyer_phone: str('buyer_phone'),
                  is_handed_over: ctx.is_handed_over === false ? 'false' : 'true',
                  sold_at: str('sold_at') ? istDateTimeLocal(str('sold_at')) : localDateTime(),
                  handover_at: str('handover_at') ? istDateTimeLocal(str('handover_at')) : localDateTime(),
                  reason: '',
                });
              } else {
                setFormAction({ kind: 'saleReverse', targetId: saleId });
                setFormValues({
                  account_id: preferenceQuery.data?.account_id ?? '',
                  cancellation_fee: '0.00',
                  cancellation_income_category_id: '',
                  reason: '',
                  effective_at: localDateTime(),
                });
              }
            }
          }}
        />
      ) : isFundRoute ? (
        <FundPanel
          companyId={currentCompany?.id ?? ''}
          userId={user?.id ?? ''}
          investmentOn={investmentOn}
          credits={fundCreditsQuery.data?.results ?? []}
          returns={returnsQuery.data?.results ?? []}
          investors={investors}
          branches={branches}
          branchId={branchId}
          onBranch={(value) => { setBranchId(value); setPage(1); setReturnsPage(1); }}
          selectedInvestorId={investorFilterId}
          onInvestorFilter={(value) => { setInvestorFilterId(value); setPage(1); setReturnsPage(1); }}
          onAddInvestor={() => startForm('investor')}
          onEditInvestor={(investor) => startForm('investorEdit', investor.id)}
          onCredit={(investorId) => startForm('fundCredit', investorId)}
          onEditCredit={(credit) => startForm('fundCreditEdit', credit.id)}
          onCorrectCredit={(credit) => startForm('fundCreditCorrection', credit.id)}
          onReturn={(investorId) => startForm('principalReturn', investorId)}
          page={page}
          hasPrevious={Boolean(currentPage?.previous)}
          hasNext={Boolean(currentPage?.next)}
          onPage={setPage}
          returnPage={returnsPage}
          returnHasPrevious={Boolean(returnsQuery.data?.previous)}
          returnHasNext={Boolean(returnsQuery.data?.next)}
          onReturnPage={setReturnsPage}
          canProfileWrite={allModuleStatesLoaded && investmentOn}
          canFundWrite={allModuleStatesLoaded && investmentOn && moduleOn(ACCOUNTING_MODULE)}
          canCreditCorrection={allModuleStatesLoaded && investmentOn}
          companyAccountant={companyAccountant}
          accounts={accounts.filter((a) => a.is_active)}
          interimOverview={interimOverviewQuery.data ?? null}
          interimLoading={interimOverviewQuery.isLoading}
          onInterimRefresh={async () => {
            if (!currentCompany || !user) return;
            await Promise.all([
              queryClient.invalidateQueries({ queryKey: queryKeys.phase5.interimOverview(user.id, currentCompany.id, branchId || undefined, investorFilterId || undefined) }),
              queryClient.invalidateQueries({ queryKey: queryKeys.phase5.fundSummary(user.id, currentCompany.id, branchId || undefined, investorFilterId || undefined) }),
              queryClient.invalidateQueries({ queryKey: queryKeys.accountingBase(user.id, currentCompany.id) }),
            ]);
          }}
        />
      ) : isSalesRoute ? (
        <SalesPanel
          routeKey={routeKey}
          sales={sales}
          includeReversed={includeReversedSales}
          onToggleIncludeReversed={(next) => { setIncludeReversedSales(next); setPage(1); }}
          branches={branches}
          branchId={branchId}
          onBranch={(value) => { setBranchId(value); setPage(1); }}
          investors={investors}
          investorId={investorFilterId}
          onInvestor={(value) => { setInvestorFilterId(value); setPage(1); }}
          search={search}
          onSearch={(value) => { setSearch(value); setPage(1); }}
          onReceipt={(sale) => startForm('saleReceipt', sale.id)}
          onRefund={(sale) => startForm('saleRefund', sale.id)}
          onCorrection={(sale) => startForm('saleCorrection', sale.id)}
          onHandover={(sale) => startForm('saleHandover', sale.id)}
          onReverse={(sale) => startForm('saleReverse', sale.id)}
          onOpenWorkspace={onOpenVehicleWorkspace ? (sale) => onOpenVehicleWorkspace(sale.vehicle_id) : undefined}
          page={page}
          hasPrevious={Boolean(currentPage?.previous)}
          hasNext={Boolean(currentPage?.next)}
          onPage={setPage}
          canRead={canRead}
          canVehicleWrite={allModuleStatesLoaded && moduleOn(VEHICLE_MODULE)}
          canAccountingWrite={allModuleStatesLoaded && moduleOn(ACCOUNTING_MODULE)}
          canInvestmentWrite={allModuleStatesLoaded && investmentOn}
        />
      ) : (
        <VehiclePanel
          companyName={currentCompany?.name}
          routeKey={routeKey === 'Investor Ledger' ? 'Stock / Investor' : routeKey}
          highlightAction={highlightAction}
          onClearHighlightAction={onClearHighlightAction}
          vehicles={vehicles}
          selectedVehicle={selectedVehicle}
          onViewWorkers={moduleOn('labour') ? setWorkersVehicle : undefined}
          purchase={purchase}
          expenses={expenses}
          sale={saleDetailQuery.data ?? null}
          financialPosition={financialPositionQuery.data ?? null}
          reversedSales={vehicleReversedSalesQuery.data ?? []}
          investorOverdraftAmount={positionInvestorOverdraft}
          onApplyProfitToOverdraft={(resultId, suggestedMax) => {
            startForm('overdraftRefill', resultId);
            setFormValues((previous) => ({ ...previous, amount: suggestedMax, reason: 'Apply earned Profit to refill Company Capital overdraft' }));
          }}
          canConfirmResult={companyAccountant && allModuleStatesLoaded && moduleOn(VEHICLE_MODULE) && moduleOn(ACCOUNTING_MODULE) && (!financialPositionQuery.data?.investor_id || investmentOn)}
          canPayInvestorProfit={canPayInvestorProfit}
          onPrincipalRefundReview={() => {
            const position = financialPositionQuery.data;
            if (!position?.sale_id) return;
            startForm('principalRefundReview', position.sale_id);
            setFormValues({ expected_source_version: position.source_version });
          }}
          onCapitalRecovery={() => {
            const position = financialPositionQuery.data;
            if (!position?.sale_id) return;
            startForm('capitalRecovery', position.sale_id);
            setFormValues({ expected_source_version: position.source_version });
          }}
          onPayInvestorProfit={(resultId) => startForm('profitPayment', resultId)}
          canCreateInvestorLossOffset={canCreateInvestorLossOffset}
          lossOffsetOptions={lossOffsetOptionsQuery.data ?? null}
          lossOffsetOptionsLoading={lossOffsetOptionsQuery.isLoading}
          lossOffsetOptionsError={lossOffsetOptionsQuery.error instanceof Error ? lossOffsetOptionsQuery.error.message : null}
          creatingInvestorLossOffset={profitLossOffsetMutation.isPending}
          investorLossOffsetError={profitLossOffsetMutation.error instanceof Error ? profitLossOffsetMutation.error.message : null}
          onCreateInvestorLossOffset={(lossResultId, profitResultId, amount, reason) => {
            profitLossOffsetMutation.reset();
            return profitLossOffsetMutation.mutateAsync({ lossResultId, profitResultId, amount, reason });
          }}
          confirmingResult={resultConfirmationMutation.isPending}
          resultConfirmationError={resultConfirmationMutation.error instanceof Error ? resultConfirmationMutation.error.message : null}
          onConfirmResult={(reason, loss) => {
            if (!selectedVehicleId || !financialPositionQuery.data) return;
            resultConfirmationMutation.mutate({ vehicleId: selectedVehicleId, sourceVersion: financialPositionQuery.data.source_version, reason, loss });
          }}
          canEndResponsibility={companyAccountant && allModuleStatesLoaded && moduleOn(VEHICLE_MODULE)}
          endingResponsibility={endResponsibilityMutation.isPending}
          endResponsibilityError={endResponsibilityMutation.error instanceof Error ? endResponsibilityMutation.error.message : null}
          onEndResponsibility={(reason) => {
            if (!selectedVehicleId) return Promise.resolve();
            endResponsibilityMutation.reset();
            return endResponsibilityMutation.mutateAsync({ vehicleId: selectedVehicleId, reason });
          }}
          branches={branches}
          branchId={branchId}
          investors={investors}
          investorId={investorFilterId}
          hasWorkersOnly={hasWorkersOnly}
          workerDate={workerDate}
          onWorkerDate={(val) => { setWorkerDate(val); setPage(1); setSelectedVehicleId(null); }}
          onToggleHasWorkers={() => {
            setHasWorkersOnly((prev) => {
              const next = !prev;
              if (next && !workerDate) setWorkerDate(istDateString());
              return next;
            });
            setPage(1);
            setSelectedVehicleId(null);
          }}
          onInvestor={(value) => { setInvestorFilterId(value); setPage(1); setSelectedVehicleId(null); }}
          search={search}
          onSearch={(value) => { setSearch(value); setPage(1); setSelectedVehicleId(null); }}
          onBranch={(value) => { setBranchId(value); setPage(1); setDetailPage(1); setSelectedVehicleId(null); }}
          onSelectVehicle={(vehicle) => { setSelectedVehicleId((current) => current === vehicle.id ? null : vehicle.id); setDetailPage(1); }}
          onAddVehicle={() => startForm('vehicle')}
          onEditVehicle={(vehicle) => startEditWithSoldGuard('vehicleEdit', vehicle.id)}
          onDeactivateVehicle={(vehicle) => startForm('vehicleDeactivate', vehicle.id)}
          onReassignInvestor={(vehicle) => startForm('vehicleReassignInvestor', vehicle.id)}
          onPurchase={(vehicle) => { setSelectedVehicleId(vehicle.id); startForm('purchase', vehicle.id); }}
          onPurchaseReverse={(item) => startForm('purchaseReverse', item.id)}
          onAddExpense={(vehicle) => {
            setSelectedVehicleId(vehicle.id);
            if (vehicle.is_sold) {
              setSoldEditWarning({ kind: 'expense', targetId: vehicle.id });
            } else {
              startForm('expense', vehicle.id);
            }
          }}
          onPurchasePayment={(item) => startForm('purchasePayment', item.id)}
          onPrintSellerReceipt={() => setSellerReceiptOpen(true)}
          onPurchaseRefund={(item) => startForm('purchaseRefund', item.id)}
          onPurchaseCorrection={(item) => startEditWithSoldGuard('purchaseCorrection', item.id)}
          onExpensePayment={(item) => startForm('expensePayment', item.id)}
          onExpenseRefund={(item) => startForm('expenseRefund', item.id)}
          onExpenseCorrection={(item) => startForm('expenseCorrection', item.id)}
          onExpenseReverse={(item) => startForm('expenseReverse', item.id)}
          onExpenseSupplierReturn={(item) => {
            setFormAction({ kind: 'expenseSupplierReturn', targetId: item.id });
            setFormValues({
              amount: item.supplier_net_credit ?? item.amount,
              reason: '',
              reference: '',
            });
          }}
          onSale={(vehicle) => startForm('sale', vehicle.id)}
          onSaleReceipt={(item) => startForm('saleReceipt', item.id)}
          onSaleRefund={(item) => startForm('saleRefund', item.id)}
          onSaleCorrection={(item) => startForm('saleCorrection', item.id)}
          onSaleHandover={(item) => startForm('saleHandover', item.id)}
          onSaleReverse={(item) => startForm('saleReverse', item.id)}
          onMove={(vehicle) => startForm('vehicleMove', vehicle.id)}
          onOpenGarageJobs={onSelectRoute ? () => onSelectRoute('Garage Jobs') : undefined}
          page={page}
          hasPrevious={Boolean(vehiclesQuery.data?.previous)}
          hasNext={Boolean(vehiclesQuery.data?.next)}
          onPage={setPage}
          loading={isLoading}
          canVehicleWrite={allModuleStatesLoaded && moduleOn(VEHICLE_MODULE)}
          canAccountingWrite={allModuleStatesLoaded && moduleOn(ACCOUNTING_MODULE)}
          canInvestmentWrite={allModuleStatesLoaded && moduleOn(INVESTMENT_MODULE)}
          companyAccountant={companyAccountant}
          detailLoading={Boolean(selectedVehicleId) && (requestedVehicleQuery.isLoading || purchasesQuery.isLoading || expensesQuery.isLoading || saleDetailQuery.isLoading || financialPositionQuery.isLoading)}
          detailPage={detailPage}
          detailHasPrevious={Boolean(expensesQuery.data?.previous)}
          detailHasNext={Boolean(expensesQuery.data?.next)}
          expenseRunningCapitalTotal={purchasesQuery.isSuccess && expensesQuery.isSuccess ? expensesQuery.data?.running_capital_total : undefined}
          onDetailPage={setDetailPage}
        />
      )}
    </div>
  );
};

function formTitle(kind: FormKind): string {
  const titles: Record<FormKind, string> = {
    capitalRecovery: 'Confirm capital recovery',
    principalRefundReview: 'Confirm Buyer principal refund obligation',
    vehicle: 'Register stock vehicle',
    vehicleEdit: 'Edit vehicle details',
    vehicleDeactivate: 'Deactivate vehicle',
    vehicleReassignInvestor: 'Reassign Vehicle Investor',
    purchase: 'Record vehicle purchase', purchasePayment: 'Pay seller installment', purchaseRefund: 'Record seller refund', purchaseCorrection: 'Edit purchase & funding', purchaseReverse: 'Reverse mistaken purchase',
    expense: 'Add vehicle expense', expensePayment: 'Pay vehicle expense installment', expenseRefund: 'Record expense refund', expenseCorrection: 'Edit vehicle expense', expenseReverse: 'Delete (reverse) vehicle expense', expenseSupplierReturn: 'Supplier return (credit note)', sale: 'Confirm vehicle sale',
    saleHandover: 'Mark vehicle handed over', saleReceipt: 'Record buyer receipt', saleRefund: 'Record buyer refund', saleCorrection: 'Correct Sale details', saleReverse: 'Reverse Sale / Return to Unsold', investor: 'Create investor profile', investorEdit: 'Edit investor profile', fundCredit: 'Record investor fund credit', fundCreditEdit: 'Edit or Reverse Fund Credit', fundCreditCorrection: 'Correct Fund Credit Investor', principalReturn: 'Return unused principal', vehicleMove: 'Move vehicle to another Branch', profitPayment: 'Pay Investor Vehicle Profit', overdraftRefill: 'Apply Profit to Company Capital Overdraft',
  };
  return titles[kind];
}

function formHelp(kind: FormKind): string {
  if (kind === 'purchase') return 'The vehicle cost and funding sources are saved once; seller payments are separate records.';
  if (kind === 'purchaseReverse') return 'Reverses a mistaken unsold, expense-free Purchase and releases Investor Fund allocation. Any net Seller payment is refunded back to the chosen Cash/Bank account.';
  if (kind === 'vehicleDeactivate') return 'Archives an unsold vehicle that has no active purchase or expenses.';
  if (kind === 'vehicleReassignInvestor') return 'Atomically switches this Vehicle Purchase, active Expenses, and Investor responsibility to the selected Investor or Company Running Capital.';
  if (kind === 'expense') return 'Add one or more vehicle costs below. Optional payment can be recorded in the same step.';
  if (kind === 'expenseRefund') return 'Record the full money received once. Any excess is a separate Company Income entry with its own category and note.';
  if (kind === 'purchaseCorrection' || kind === 'expenseCorrection' || kind === 'saleCorrection') return 'The server validates paid/refunded amounts, investor limits, and records an audited correction (reconciling capital recovery/result if applicable).';
  if (kind === 'expenseReverse') return 'Soft-deletes (reverses) this expense from vehicle cost & investor funding, restoring paid cash/bank balances via an audited reversal entry.';
  if (kind === 'expenseSupplierReturn') return 'Records a supplier return / credit note, reducing both the linked shop balance due and this vehicle expense amount.';
  if (kind === 'saleReverse') return 'Cancels this Sale via an audited reversal entry and returns the vehicle to Unsold (including open post-confirmation deals before Profit payout). Optional cancellation fees stay as Company Income.';
  if (kind === 'fundCredit') return 'One actual bank transfer or cash receipt belongs to one Investor Fund Credit.';
  if (kind === 'fundCreditEdit') return 'Updates post an audited Accounting reversal and replacement entry. Cancel / Void Entry reverses an unused credit out of the Cash/Bank ledger.';
  if (kind === 'fundCreditCorrection') return 'The original credit and Cash/Bank movement stay unchanged. If the credit was used or returned, review the related Investor calculations manually.';
  if (kind === 'principalReturn') return 'Only unused Investor principal can be returned. The server allocates the return using the credit ledger.';
  if (kind === 'profitPayment') return 'This records an actual payment against the confirmed Investor share for this Sale. It does not reconcile the whole Profit period.';
  if (kind === 'overdraftRefill') return 'Non-cash settlement: applies earned Investor Profit to restore negative Investor Fund lot(s) without creating Cash/Bank movements.';
  return 'The server validates Company scope, module availability and the financial limits before saving.';
}

function fieldsForAction(kind: FormAction, context: {
  branches: FieldOption[]; accounts: AccountingAccount[]; investors: Phase5Investor[]; vehicles: Phase5Vehicle[];
  purchase: Phase5Purchase | null; sale: Phase5Sale | null; expense: Phase5Expense | null; fundCredit: Phase5FundCredit | null; incomeCategories: AccountingCategory[]; companyAccountant: boolean; investmentOn: boolean;
  initialPaymentAmount: string; initialReceiptAmount: string; investorFundAmount: string; refundAmount: string; cancellationFeeAmount?: string; investorProfitRemaining: string; fundCreditEditMode?: string; hideExpenseAmount?: boolean; isHandedOver?: boolean;
}): FieldSpec[] {
  const branchFields: FieldSpec[] = [{ key: 'branch_id', label: 'Branch', type: 'select', required: true, options: context.branches }];
  const accountFields: FieldSpec[] = [{ key: 'account_id', label: 'Cash / Bank account', type: 'select', required: true, options: context.accounts.filter((account) => account.is_active).map((account) => ({ value: account.id, label: `${account.label} · ${account.account_type}` })), help: kind.kind === 'profitPayment' ? undefined : 'Your last successfully saved account is selected automatically when available.' }];
  const fundUsed = (value: string) => {
    try { return moneyCents(value) > 0n; } catch { return false; }
  };
  const investorFields: FieldSpec[] = [{ key: 'investor_id', label: 'Investor', type: 'select', required: fundUsed(context.investorFundAmount), options: context.investors.map((investor) => ({ value: investor.id, label: investor.name })) }];
  const purchasePaymentFields = fundUsed(context.initialPaymentAmount) ? accountFields : [];
  const vehiclePaymentFields: FieldSpec[] = context.accounts.some((account) => account.is_active)
    ? [{ ...accountFields[0], required: fundUsed(context.initialPaymentAmount) }]
    : purchasePaymentFields;
  const refundExcess = kind.kind === 'expenseRefund' && context.expense !== null && (() => {
    try { return moneyCents(context.refundAmount) > moneyCents(context.expense.net_paid); } catch { return false; }
  })();
  const money = (key: string, label: string, required = true): FieldSpec => ({ key, label, type: 'money', required, placeholder: '0.00' });
  const date = (key = 'effective_at', label = 'Effective date and time'): FieldSpec => ({ key, label, type: 'datetime' });
  const text = (key: string, label: string, required = true, help?: string): FieldSpec => ({ key, label, type: 'text', required, help });
  switch (kind.kind) {
    case 'vehicle': return [text('registration', 'Registration'), text('model', 'Model / description'), ...branchFields, money('purchase_cost', 'Purchase cost'), money('discount_amount', 'Discount (₹, optional)', false), text('discount_reason', 'Discount reason (optional)', false), text('seller_name', 'Seller name'), text('seller_phone', 'Seller phone', false), ...(context.companyAccountant && context.investmentOn ? [...investorFields, money('investor_fund_amount', 'Investor Fund allocation', false)] : []), ...(context.companyAccountant ? [money('running_capital_amount', 'Running Capital allocation', false)] : []), money('initial_payment_amount', 'Initial seller payment (0 allowed)', false), ...vehiclePaymentFields, date('purchased_at', 'Purchase date')];
    case 'vehicleEdit': return [
      text('registration', 'Registration'),
      text('model', 'Model / description'),
      { ...money('expected_selling_price', 'Expected / Asking selling price (optional)', false), help: 'Quote price only — does not record a Sale or affect accounts.' },
      ...(context.purchase ? [
        money('purchase_cost', 'Purchase cost'),
        text('seller_name', 'Seller name'),
        text('seller_phone', 'Seller phone', false),
        ...(context.companyAccountant && context.investmentOn ? [...investorFields, money('investor_fund_amount', 'Investor Fund allocation', false)] : []),
        ...(context.companyAccountant ? [money('running_capital_amount', 'Running Capital allocation', false)] : []),
        date('purchased_at', 'Purchase date'),
        text('reason', 'Reason (required for cost/funding changes)', false),
      ] : []),
    ];
    case 'purchase': return [money('purchase_cost', 'Purchase cost'), money('discount_amount', 'Discount (₹, optional)', false), text('discount_reason', 'Discount reason (optional)', false), text('seller_name', 'Seller name'), text('seller_phone', 'Seller phone', false), ...(context.companyAccountant && context.investmentOn ? [...investorFields, money('investor_fund_amount', 'Investor Fund allocation', false)] : []), ...(context.companyAccountant ? [money('running_capital_amount', 'Running Capital allocation', false)] : []), money('initial_payment_amount', 'Initial seller payment (0 allowed)', false), ...purchasePaymentFields, date('purchased_at', 'Purchase date')];
    case 'purchasePayment': {
      const p = context.purchase;
      const unfundedCents = p ? (moneyCents(p.purchase_cost) - moneyCents(p.investor_fund_amount) - moneyCents(p.running_capital_amount)) : 0n;
      const payAllocFields: FieldSpec[] = context.companyAccountant && unfundedCents > 0n && context.investmentOn && !p?.investor_id
        ? [{ key: 'investor_id', label: 'Investor (optional for fund allocation)', type: 'select' as const, required: false, options: context.investors.map((investor) => ({ value: investor.id, label: investor.name })) }]
        : [];
      return [...accountFields, money('amount', 'Installment amount'), ...payAllocFields, text('reference', 'Reference', false), date()];
    }
    case 'purchaseRefund': return [...accountFields, money('amount', 'Refund received'), date()];
    case 'purchaseReverse': {
      const hasPaid = Boolean(context.purchase && moneyCents(context.purchase.seller_paid) > 0n);
      return [
        ...(hasPaid ? accountFields : []),
        { key: 'deactivate_vehicle', label: 'Also deactivate this Vehicle', type: 'checkbox', required: false },
        text('reason', 'Reason for reversing purchase'),
        date('effective_at', 'Reversal date and time'),
      ];
    }
    case 'vehicleDeactivate': return [text('reason', 'Reason for deactivating vehicle', false)];
    case 'vehicleReassignInvestor': return [
      {
        key: 'target_investor_id',
        label: 'Target Funding Owner',
        type: 'select',
        required: false,
        emptyLabel: 'Company Running Capital only',
        options: context.investors.filter((inv) => inv.is_active).map((inv) => ({ value: inv.id, label: `Investor Fund · ${inv.name}` })),
      },
      text('reason', 'Reason for Investor reassignment'),
    ];
    case 'purchaseCorrection': return [money('purchase_cost', 'Corrected purchase cost'), money('discount_amount', 'Discount (₹, optional)', false), text('discount_reason', 'Discount reason (optional)', false), text('seller_name', 'Seller name'), text('seller_phone', 'Seller phone', false), ...(context.companyAccountant && context.investmentOn ? [...investorFields, money('investor_fund_amount', 'Investor Fund allocation', false)] : []), ...(context.companyAccountant ? [money('running_capital_amount', 'Running Capital allocation', false)] : []), date('purchased_at', 'Purchase date'), text('reason', 'Reason (optional)', false)];
    case 'expense': return [...(context.hideExpenseAmount ? [] : [money('amount', 'Total vehicle expense')]), money('discount_amount', 'Discount (₹, optional)', false), text('discount_reason', 'Discount reason (optional)', false), text('description', 'Expense description (optional)', false), ...(context.companyAccountant && context.investmentOn ? [{ key: 'investor_id', label: 'Investor', type: 'select' as const, options: context.investors.map((investor) => ({ value: investor.id, label: investor.name })), help: 'Available Investor Fund is used first; Company Running Capital covers the balance.' }] : []), date()];
    case 'expensePayment': return [...accountFields, money('amount', 'Installment amount'), text('reference', 'External reference (bank ID / cash voucher)'), date()];
    case 'expenseRefund': {
      const fields: FieldSpec[] = [...accountFields, money('amount', 'Actual refund received')];
      if (!refundExcess) return [...fields, date()];
      fields.push(
        { key: 'excess_income_category_id', label: 'New Company Income category', type: 'select', required: true, options: context.incomeCategories.map((category) => ({ value: category.id, label: category.label })) },
        text('excess_income_description', 'New Income description', true, 'The separate Income record is created explicitly; the actual refund remains one Cash/Bank receipt.'),
      );
      return [...fields, date()];
    }
    case 'expenseCorrection': {
      const fundFields: FieldSpec[] = context.companyAccountant && context.investmentOn
        ? [{
            key: 'investor_id',
            label: 'Funding Source (Investor / Company)',
            type: 'select',
            required: false,
            emptyLabel: 'Company Running Capital only',
            options: context.investors.map((investor) => ({ value: investor.id, label: `Investor Fund · ${investor.name}` })),
            help: 'Available Investor Fund is used first; Company Running Capital covers the balance.',
          }]
        : [];
      return [
        money('amount', 'Expense amount'),
        money('discount_amount', 'Discount (₹, optional)', false),
        text('discount_reason', 'Discount reason (optional)', false),
        { key: 'category_id', label: 'Expense category (optional)', type: 'select', required: false, options: [] },
        text('description', 'Description'),
        ...fundFields,
        date('effective_at', 'Expense date and time'),
        ...(context.expense?.garage_job_status === 'COMPLETED'
          ? [{ key: 'allow_completed_garage_override', label: 'Confirm override on Completed Garage Job', type: 'checkbox' as const, required: false }]
          : []),
        text('reason', 'Reason (optional)', false),
      ];
    }
    case 'expenseReverse': return [
      ...(context.expense?.garage_job_status === 'COMPLETED'
        ? [{ key: 'allow_completed_garage_override', label: 'Confirm override on Completed Garage Job', type: 'checkbox' as const, required: false }]
        : []),
      text('reason', 'Reversal / delete reason'),
      date('effective_at', 'Reversal date and time'),
    ];
    case 'expenseSupplierReturn': return [
      money('amount', `Return amount (max ₹${context.expense?.supplier_net_credit ?? context.expense?.amount ?? '0.00'})`),
      text('reason', 'Return reason (min 3 characters)'),
      text('reference', 'Credit note / reference (optional)', false),
    ];
    case 'sale': {
      const saleReceiptFields: FieldSpec[] = fundUsed(context.initialReceiptAmount)
        ? [...accountFields, text('initial_receipt_reference', 'Receipt reference (bank ID / cash voucher)')]
        : [];
      return [
        money('sale_price', 'Sale price'),
        money('discount_amount', 'Discount (₹, optional)', false),
        text('discount_reason', 'Discount reason (optional)', false),
        text('buyer_name', 'Buyer name'),
        text('buyer_phone', 'Buyer phone'),
        money('initial_receipt_amount', 'Payment received at sale (0 allowed)', false),
        ...saleReceiptFields,
        date('sold_at', 'Sale date and time'),
        { key: 'is_handed_over', label: 'Vehicle handover status', type: 'checkbox', help: 'Checked by default. Untick if buyer has not taken delivery yet.' },
        ...(context.isHandedOver !== false ? [date('handover_at', 'Handover date and time')] : []),
      ];
    }
    case 'saleHandover': return [
      date('handover_at', 'Handover date and time'),
      text('note', 'Handover note (optional)', false),
    ];
    case 'saleReceipt': return [...accountFields, money('amount', 'Buyer payment amount'), text('reference', 'External reference (bank ID / cash voucher)'), date()];
    case 'saleRefund': return [...accountFields, money('amount', `Refund (up to ${formatMoney(context.sale?.refund_payable ?? '0.00')})`),
      ...(context.companyAccountant && context.sale?.investor_funded ? [{
        ...money('investor_principal_amount', 'Investor principal in this refund', false),
        help: 'After capital recovery, explicitly specify the principal portion, including 0.00.',
      }] : []), date()];
    case 'saleCorrection': return [
      money('sale_price', 'Corrected sale price', false),
      money('discount_amount', 'Discount (₹, optional)', false),
      text('discount_reason', 'Discount reason (optional)', false),
      text('buyer_name', 'Buyer name', false),
      text('buyer_phone', 'Buyer phone', false),
      date('sold_at', 'Sale date and time'),
      { key: 'is_handed_over', label: 'Vehicle handover status', type: 'checkbox', required: false },
      ...(context.isHandedOver !== false ? [date('handover_at', 'Handover date and time')] : []),
      text('reason', 'Reason (optional)', false),
    ];
    case 'saleReverse': {
      const netCents = context.sale ? moneyCents(context.sale.net_received) : 0n;
      const feeCents = (() => {
        try { return context.cancellationFeeAmount?.trim() ? moneyCents(context.cancellationFeeAmount.trim()) : 0n; } catch { return 0n; }
      })();
      const needsRefundAccount = netCents > feeCents;
      return [
        ...(netCents > 0n ? [money('cancellation_fee', 'Cancellation / forfeiture fee (optional)', false)] : []),
        ...(feeCents > 0n ? [{
          key: 'cancellation_income_category_id',
          label: 'Company Income category for cancellation fee',
          type: 'select' as const,
          required: true,
          options: context.incomeCategories.map((category) => ({ value: category.id, label: category.label })),
        }] : []),
        ...(needsRefundAccount ? accountFields : []),
        text('reason', 'Reason for returning to Unsold'),
        date('effective_at', 'Reversal date and time'),
      ];
    }
    case 'investor': return [text('name', 'Investor name')];
    case 'investorEdit': return [text('name', 'Investor name')];
    case 'fundCredit': return [...investorFields, ...branchFields, ...accountFields, money('amount', 'Amount'), text('reference', 'External reference (bank ID / cash voucher)'), date()];
    case 'fundCreditEdit': {
      const modeOptions: FieldOption[] = [
        { value: 'REVERSE_AND_REPLACE', label: 'Edit Details (Reverse & Replace)' },
        ...(context.fundCredit?.has_allocations ? [] : [{ value: 'REVERSE_ONLY', label: 'Cancel / Void Entry (Reverse Only)' }]),
      ];
      const modeField: FieldSpec = {
        key: 'mode',
        label: 'Edit mode',
        type: 'select',
        required: true,
        options: modeOptions,
      };
      if (context.fundCreditEditMode === 'REVERSE_ONLY') {
        return [modeField, text('reason', 'Reversal reason')];
      }
      return [modeField, ...accountFields, money('amount', 'Amount'), text('reference', 'External reference (bank ID / cash voucher)'), date(), text('reason', 'Edit reason')];
    }
    case 'fundCreditCorrection': return [
      { key: 'to_investor_id', label: 'Correct Investor', type: 'select', required: true, options: context.investors.filter((investor) => investor.id !== context.fundCredit?.investor_id).map((investor) => ({ value: investor.id, label: investor.name })) },
      text('reason', 'Correction reason'),
    ];
    case 'principalReturn': return [...investorFields, ...branchFields, ...accountFields, money('amount', 'Principal returned'), text('reference', 'External reference'), date()];
    case 'principalRefundReview': return [money('principal_amount', 'Total outstanding Investor principal refund'), text('reason', 'Refund obligation confirmation reason')];
    case 'capitalRecovery': return [text('reason', 'Recovery confirmation reason')];
    case 'profitPayment': return [...accountFields, money('amount', `Investor Profit payment (up to ${formatMoney(context.investorProfitRemaining)})`), text('description', 'Note', false), date()];
    case 'overdraftRefill': return [money('amount', `Overdraft refill amount (up to ${formatMoney(context.investorProfitRemaining)}; blank = auto max)`, false), text('reason', 'Reason'), date()];
    case 'vehicleMove': return [{ key: 'to_branch_id', label: 'Destination Branch', type: 'select', required: true, options: context.branches }, text('reason', 'Reason (optional)', false)];
    default: return [];
  }
}

function buildCommand(action: FormAction, values: Record<string, string>, context: {
  selectedVehicle: Phase5Vehicle | null; purchase: Phase5Purchase | null; expenses: Phase5Expense[]; sales: Phase5Sale[]; saleDetail: Phase5Sale | null;
  investors: Phase5Investor[]; investorFilterId: string; branches: Array<BranchSummary | BranchListItem>; companyAccountant: boolean; investmentOn: boolean;
  expenseInventory?: InventoryAttachmentState;
}): FormCommand {
  const amount = values.amount || '0.00';
  const investorFund = values.investor_fund_amount || '0.00';
  const explicitRunningCapital = values.running_capital_amount?.trim() ? values.running_capital_amount : '0.00';
  const validateExplicitFunding = (total: string, fund: string, run: string) => {
    const remaining = moneyCents(total) - moneyCents(fund) - moneyCents(run);
    if (remaining < 0n) throw new Error('Investor Fund and Running Capital cannot exceed the total Purchase cost.');
  };
  switch (action.kind) {
    case 'vehicle': {
      const fundUsed = moneyCents(investorFund) > 0n;
      const payment = values.initial_payment_amount || '0.00';
      validateExplicitFunding(values.purchase_cost, investorFund, explicitRunningCapital);
      return { module: 'vehicle-management', suffix: 'stock-vehicles/', body: {
        registration: values.registration, model: values.model, branch_id: values.branch_id,
        purchase_cost: values.purchase_cost,
        ...(values.discount_amount?.trim() ? { discount_amount: values.discount_amount.trim() } : {}),
        ...(values.discount_reason?.trim() ? { discount_reason: values.discount_reason.trim() } : {}),
        seller_name: values.seller_name, seller_phone: values.seller_phone ?? '',
        investor_id: fundUsed ? values.investor_id : null, investor_fund_amount: investorFund,
        running_capital_amount: explicitRunningCapital,
        purchased_at: values.purchased_at ? toIso(values.purchased_at) : undefined,
        allow_future_date: isFutureDateTime(values.purchased_at),
        initial_payment_amount: payment,
        initial_payment_account_id: moneyCents(payment) > 0n ? values.account_id : null,
      } };
    }
    case 'purchase': {
      if (!context.selectedVehicle || context.selectedVehicle.id !== action.targetId) throw new Error('Reload the Vehicle before recording its Purchase.');
      const fundUsed = moneyCents(investorFund) > 0n;
      const payment = values.initial_payment_amount || '0.00';
      validateExplicitFunding(values.purchase_cost, investorFund, explicitRunningCapital);
      return { module: 'vehicle-management', suffix: 'purchases/', body: {
        vehicle_id: context.selectedVehicle.id, branch_id: context.selectedVehicle.branch_id,
        purchase_cost: values.purchase_cost,
        ...(values.discount_amount?.trim() ? { discount_amount: values.discount_amount.trim() } : {}),
        ...(values.discount_reason?.trim() ? { discount_reason: values.discount_reason.trim() } : {}),
        seller_name: values.seller_name, seller_phone: values.seller_phone ?? '',
        investor_id: fundUsed ? values.investor_id : null, investor_fund_amount: investorFund,
        running_capital_amount: explicitRunningCapital,
        purchased_at: values.purchased_at ? toIso(values.purchased_at) : undefined,
        allow_future_date: isFutureDateTime(values.purchased_at),
        initial_payment_amount: payment,
        initial_payment_account_id: moneyCents(payment) > 0n ? values.account_id : null,
      } };
    }
    case 'vehicleEdit': return { module: 'vehicle-management', suffix: `vehicles/${action.targetId}/`, method: 'PATCH', body: { registration: values.registration, model: values.model } };
    case 'purchasePayment': {
      const allocFund = values.investor_fund_amount?.trim();
      const allocRun = values.running_capital_amount?.trim();
      const hasAlloc = Boolean(allocFund || allocRun);
      return {
        module: 'vehicle-management',
        suffix: `purchases/${action.targetId}/installments/`,
        body: {
          account_id: values.account_id,
          amount,
          reference: values.reference ?? '',
          effective_at: toIso(values.effective_at),
          ...(hasAlloc ? {
            ...(values.investor_id ? { investor_id: values.investor_id } : {}),
            investor_fund_amount: allocFund || '0.00',
            running_capital_amount: allocRun || '0.00',
          } : {}),
        },
      };
    }
    case 'purchaseRefund': return { module: 'vehicle-management', suffix: `purchases/${action.targetId}/refunds/`, body: { account_id: values.account_id, amount, effective_at: toIso(values.effective_at) } };
    case 'purchaseReverse': return {
      module: 'vehicle-management',
      suffix: `purchases/${action.targetId}/reverse/`,
      body: {
        reason: (values.reason ?? '').trim(),
        ...(values.account_id ? { account_id: values.account_id } : {}),
        ...(values.effective_at ? { effective_at: toIso(values.effective_at) } : {}),
        deactivate_vehicle: values.deactivate_vehicle !== 'false',
      },
    };
    case 'vehicleDeactivate': return {
      module: 'vehicle-management',
      suffix: `vehicles/${action.targetId}/deactivate/`,
      body: { reason: (values.reason ?? '').trim() || 'Mistaken vehicle entry' },
    };
    case 'vehicleReassignInvestor': return {
      module: 'vehicle-management',
      suffix: `vehicles/${action.targetId}/reassign-investor/`,
      body: {
        target_investor_id: values.target_investor_id || null,
        reason: (values.reason ?? '').trim(),
      },
    };
    case 'purchaseCorrection': {
      const checkInvestor = context.companyAccountant && context.investmentOn;
      const validated = validatePurchaseFundingInputs(
        values.purchase_cost,
        investorFund,
        values.investor_id ?? '',
        checkInvestor,
      );
      if (!(values.seller_name ?? '').trim()) throw new Error('Seller name is required.');
      return {
        module: 'vehicle-management',
        suffix: `purchases/${action.targetId}/corrections/`,
        body: {
          purchase_cost: validated.cost,
          ...(values.discount_amount?.trim() ? { discount_amount: values.discount_amount.trim() } : {}),
          ...(values.discount_reason !== undefined && values.discount_reason.trim() ? { discount_reason: values.discount_reason.trim() } : {}),
          ...(checkInvestor ? {
            investor_id: validated.investorId,
            investor_fund_amount: validated.fund,
          } : {}),
          ...(values.running_capital_amount?.trim() ? { running_capital_amount: values.running_capital_amount } : {}),
          seller_name: values.seller_name.trim(),
          seller_phone: (values.seller_phone ?? '').trim(),
          purchased_at: values.purchased_at ? toIso(values.purchased_at) : undefined,
          allow_future_date: isFutureDateTime(values.purchased_at),
          reason: values.reason?.trim() || values.discount_reason?.trim() || (values.discount_amount?.trim() ? 'Bill discount applied' : 'Purchase updated'),
        },
      };
    }
    case 'expense': {
      if (!context.selectedVehicle || context.selectedVehicle.id !== action.targetId) throw new Error('Reload the Vehicle before adding an expense.');
      if (context.expenseInventory?.productId) {
        return { module: 'vehicle-management', suffix: `vehicles/${context.selectedVehicle.id}/expenses/`, body: {
          description: (values.description ?? '').trim(),
          ...(values.category_id ? { category_id: values.category_id } : {}),
          inventory_product_id: context.expenseInventory.productId,
          inventory_quantity: context.expenseInventory.quantity,
          inventory_price_type: context.expenseInventory.priceType,
          fitting_charge: context.expenseInventory.fittingCharge || '0.00',
          investor_id: values.investor_id || null,
          effective_at: toIso(values.effective_at),
        } };
      }
      return { module: 'vehicle-management', suffix: `vehicles/${context.selectedVehicle.id}/expenses/`, body: {
        amount,
        ...(values.discount_amount?.trim() ? { discount_amount: values.discount_amount.trim() } : {}),
        ...(values.discount_reason?.trim() ? { discount_reason: values.discount_reason.trim() } : {}),
        description: (values.description ?? '').trim(),
        ...(values.category_id ? { category_id: values.category_id } : {}),
        investor_id: values.investor_id || null,
        effective_at: toIso(values.effective_at),
      } };
    }
    case 'expensePayment': return { module: 'vehicle-management', suffix: `expenses/${action.targetId}/installments/`, body: { account_id: values.account_id, amount, reference: values.reference, effective_at: toIso(values.effective_at) } };
    case 'expenseRefund': {
      const expense = context.expenses.find((row) => row.id === action.targetId);
      const hasExcess = Boolean(expense && moneyCents(amount) > moneyCents(expense.net_paid));
      const destinationFields = hasExcess
        ? {
            excess_income_category_id: values.excess_income_category_id,
            excess_income_description: values.excess_income_description,
          }
        : {};
      return { module: 'vehicle-management', suffix: `expenses/${action.targetId}/refunds/`, body: {
        account_id: values.account_id,
        amount,
        ...destinationFields,
        effective_at: toIso(values.effective_at),
      } };
    }
    case 'expenseCorrection': {
      const fundingBody = context.companyAccountant && context.investmentOn
        ? (values.investor_id
            ? { investor_id: values.investor_id, company_only: false }
            : { investor_id: null, company_only: true })
        : {};
      return {
        module: 'vehicle-management',
        suffix: `expenses/${action.targetId}/corrections/`,
        body: {
          amount,
          ...(values.discount_amount?.trim() ? { discount_amount: values.discount_amount.trim() } : {}),
          ...(values.discount_reason?.trim() ? { discount_reason: values.discount_reason.trim() } : {}),
          category_id: values.category_id || null,
          description: values.description ?? '',
          ...(values.effective_at ? { effective_at: toIso(values.effective_at) } : {}),
          ...fundingBody,
          ...(values.allow_completed_garage_override !== 'false' && context.expenses.find((row) => row.id === action.targetId)?.garage_job_status === 'COMPLETED'
            ? { allow_completed_garage_override: true }
            : {}),
          reason: values.reason?.trim() || values.discount_reason?.trim() || (values.discount_amount?.trim() ? 'Bill discount applied' : 'Expense updated'),
        },
      };
    }
    case 'expenseReverse': return {
      module: 'vehicle-management',
      suffix: `expenses/${action.targetId}/reverse/`,
      body: {
        reason: values.reason,
        ...(values.effective_at ? { effective_at: toIso(values.effective_at) } : {}),
        ...(values.allow_completed_garage_override !== 'false' && context.expenses.find((row) => row.id === action.targetId)?.garage_job_status === 'COMPLETED'
          ? { allow_completed_garage_override: true }
          : {}),
      },
    };
    case 'expenseSupplierReturn': return {
      module: 'vehicle-management',
      suffix: `expenses/${action.targetId}/supplier-return/`,
      body: {
        amount: values.amount,
        reason: values.reason,
        ...(values.reference?.trim() ? { reference: values.reference.trim() } : {}),
      },
    };
    case 'sale': {
      if (!context.selectedVehicle || context.selectedVehicle.id !== action.targetId) throw new Error('Reload the Vehicle before confirming its Sale.');
      const initialReceipt = values.initial_receipt_amount || '0.00';
      const hasInitialReceipt = moneyCents(initialReceipt) > 0n;
      const isHandedOver = values.is_handed_over !== 'false';
      return { module: 'vehicle-management', suffix: 'sales/', body: {
        vehicle_id: context.selectedVehicle.id,
        branch_id: context.selectedVehicle.branch_id,
        sale_price: values.sale_price,
        ...(values.discount_amount?.trim() ? { discount_amount: values.discount_amount.trim() } : {}),
        ...(values.discount_reason?.trim() ? { discount_reason: values.discount_reason.trim() } : {}),
        buyer_name: values.buyer_name,
        buyer_phone: values.buyer_phone,
        sold_at: values.sold_at ? toIso(values.sold_at) : undefined,
        is_handed_over: isHandedOver,
        ...(isHandedOver && values.handover_at ? { handover_at: toIso(values.handover_at) } : {}),
        ...(hasInitialReceipt ? {
          initial_receipt_amount: initialReceipt,
          initial_receipt_account_id: values.account_id,
          initial_receipt_reference: (values.initial_receipt_reference ?? '').trim(),
        } : {}),
      } };
    }
    case 'saleHandover': return {
      module: 'vehicle-management',
      suffix: `sales/${action.targetId}/handover/`,
      body: {
        ...(values.handover_at ? { handover_at: toIso(values.handover_at) } : {}),
        ...(values.note?.trim() ? { note: values.note.trim() } : {}),
      },
    };
    case 'saleReceipt': return { module: 'vehicle-management', suffix: `sales/${action.targetId}/receipts/`, body: { account_id: values.account_id, amount, reference: values.reference, effective_at: toIso(values.effective_at) } };
    case 'saleRefund': return { module: 'vehicle-management', suffix: `sales/${action.targetId}/refunds/`, body: {
      account_id: values.account_id, amount, effective_at: toIso(values.effective_at),
      ...(values.investor_principal_amount?.trim() ? { investor_principal_amount: values.investor_principal_amount.trim() } : {}),
    } };
    case 'saleCorrection': {
      const targetSale = context.sales.find((row) => row.id === action.targetId);
      const isHandedOver = values.is_handed_over === 'false' ? false : values.is_handed_over === 'true' ? true : undefined;
      return {
        module: 'vehicle-management',
        suffix: `sales/${action.targetId}/corrections/`,
        body: {
          ...(values.sale_price?.trim() ? { sale_price: values.sale_price.trim() } : {}),
          ...(values.discount_amount?.trim() ? { discount_amount: values.discount_amount.trim() } : {}),
          ...(values.discount_reason?.trim() ? { discount_reason: values.discount_reason.trim() } : {}),
          ...(values.buyer_name?.trim() && values.buyer_name.trim() !== targetSale?.buyer_name ? { buyer_name: values.buyer_name.trim() } : {}),
          ...(values.buyer_phone?.trim() && values.buyer_phone.trim() !== targetSale?.buyer_phone ? { buyer_phone: values.buyer_phone.trim() } : {}),
          ...(values.sold_at ? { sold_at: toIso(values.sold_at) } : {}),
          ...(isHandedOver !== undefined && isHandedOver !== targetSale?.is_handed_over ? { is_handed_over: isHandedOver } : {}),
          ...(isHandedOver === true && values.handover_at ? { handover_at: toIso(values.handover_at) } : {}),
          reason: values.reason?.trim() || values.discount_reason?.trim() || (values.discount_amount?.trim() ? 'Bill discount applied' : 'Sale updated'),
        },
      };
    }
    case 'saleReverse': {
      const cancellationFee = values.cancellation_fee?.trim() || '0.00';
      const hasFee = moneyCents(cancellationFee) > 0n;
      return {
        module: 'vehicle-management',
        suffix: `sales/${action.targetId}/reverse/`,
        body: {
          reason: (values.reason ?? '').trim(),
          ...(hasFee ? {
            cancellation_fee: cancellationFee,
            cancellation_income_category_id: values.cancellation_income_category_id || null,
          } : {}),
          ...(values.account_id ? { account_id: values.account_id } : {}),
          ...(values.effective_at ? { effective_at: toIso(values.effective_at) } : {}),
        },
      };
    }
    case 'investor': return { module: 'investment', suffix: 'investors/', body: { name: values.name } };
    case 'investorEdit': return { module: 'investment', suffix: `investors/${action.targetId}/`, body: { name: values.name }, method: 'PATCH' };
    case 'fundCredit': return { module: 'investment', suffix: 'fund/credits/', body: { investor_id: values.investor_id, branch_id: values.branch_id, account_id: values.account_id, amount, reference: values.reference, effective_at: toIso(values.effective_at) } };
    case 'fundCreditEdit': {
      const mode = values.mode || 'REVERSE_AND_REPLACE';
      if (mode === 'REVERSE_ONLY') {
        return {
          module: 'investment',
          suffix: `fund/credits/${action.targetId}/edit/`,
          body: { mode, reason: (values.reason ?? '').trim() },
        };
      }
      return {
        module: 'investment',
        suffix: `fund/credits/${action.targetId}/edit/`,
        body: {
          mode,
          amount,
          account_id: values.account_id,
          reference: (values.reference ?? '').trim(),
          effective_at: toIso(values.effective_at),
          reason: (values.reason ?? '').trim(),
        },
      };
    }
    case 'fundCreditCorrection': return { module: 'investment', suffix: `fund/credits/${action.targetId}/corrections/`, body: { to_investor_id: values.to_investor_id, reason: values.reason } };
    case 'principalReturn': return { module: 'investment', suffix: 'fund/principal-returns/', body: { investor_id: values.investor_id, branch_id: values.branch_id, account_id: values.account_id, amount, reference: values.reference, effective_at: toIso(values.effective_at) } };
    case 'vehicleMove': return { module: 'vehicle-management', suffix: `vehicles/${action.targetId}/branch-movements/`, body: { to_branch_id: values.to_branch_id, reason: values.reason?.trim() || 'Branch transfer' } };
    case 'principalRefundReview': return { module: 'investment', suffix: `sales/${action.targetId}/principal-refund-reviews/`, body: { expected_source_version: values.expected_source_version, principal_amount: values.principal_amount, reason: values.reason } };
    case 'capitalRecovery': return { module: 'investment', suffix: `sales/${action.targetId}/capital-recoveries/`, body: { expected_source_version: values.expected_source_version, reason: values.reason } };
    case 'profitPayment': return { module: 'investment', suffix: `vehicle-results/${action.targetId}/profit-payments/`, body: { account_id: values.account_id, amount, effective_at: toIso(values.effective_at), description: values.description ?? '' } };
    default: throw new Error('Unknown Phase 5 action.');
  }
}

function Notice({ children, tone = 'info' }: { children: React.ReactNode; tone?: 'info' | 'warning' | 'error' | 'success' }) {
  const colors = tone === 'error'
    ? 'border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300'
    : tone === 'warning'
      ? 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200'
      : tone === 'success'
        ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300'
        : 'border-blue-100 bg-blue-50/70 text-blue-800 dark:border-blue-900 dark:bg-blue-950/20 dark:text-blue-200';
  return <div role={tone === 'error' ? 'alert' : 'status'} className={`rounded-xl border px-3 py-2 text-xs ${colors}`}>{children}</div>;
}

function BranchFilter({ branches, value, onChange }: { branches: Array<BranchSummary | BranchListItem>; value: string; onChange: (value: string) => void }) {
  if (branches.length <= 1) return null;
  return (
    <div className="min-w-0 flex-1 sm:w-44 sm:flex-initial">
      <GlassSelect
        ariaLabel="Filter by Branch"
        placeholder="All Branches"
        value={value}
        placement="overlay"
        compact
        options={branches.map((branch) => ({ value: branch.id, label: branch.name }))}
        onChange={onChange}
      />
    </div>
  );
}

function InvestorFilter({ investors, value, onChange }: { investors: Phase5Investor[]; value: string; onChange: (value: string) => void }) {
  if (!investors.length) return null;
  return (
    <div className="min-w-0 flex-1 sm:w-48 sm:flex-initial">
      <GlassSelect
        ariaLabel="Filter by Investor"
        placeholder="All Investors"
        value={value}
        placement="overlay"
        compact
        options={investors.map((investor) => ({ value: investor.id, label: investor.name }))}
        onChange={onChange}
      />
    </div>
  );
}

export function ProfitCalendarSettings(props: {
  companyId: string; userId: string; investorId: string; investorName: string; enabled: boolean; canWrite?: boolean;
}) {
  const queryClient = useQueryClient();
  const queryKey = queryKeys.phase5.profitCalendarConfigurations(
    props.userId, props.companyId, props.investorId,
  );
  const calendars = useQuery({
    queryKey,
    queryFn: ({ signal }) => (
      typeof phase5Api.profitCalendarConfigurations === 'function'
        ? phase5Api.profitCalendarConfigurations(props.companyId, props.investorId, signal)
        : Promise.resolve([])
    ),
    enabled: props.enabled && Boolean(props.companyId && props.investorId),
    retry: false,
  });
  const [effectiveStart, setEffectiveStart] = useState('');
  const [durationMonths, setDurationMonths] = useState('6');
  const mutation = useMutation({
    mutationFn: () => phase5Api.configureProfitCalendar(
      props.companyId, props.userId, props.investorId,
      { effective_start: effectiveStart, duration_months: Number(durationMonths) },
    ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey });
    },
  });
  useEffect(() => {
    const latest = calendars.data?.at(-1);
    if (latest) setDurationMonths(String(latest.duration_months));
    else setDurationMonths('6');
    setEffectiveStart('');
  }, [calendars.data, props.investorId]);

  if (!props.enabled) {
    return <Notice>Investment is OFF. Profit calendar settings remain readable only through the Investor portal; changes are disabled.</Notice>;
  }

  return (
    <section className="mb-3 rounded-xl border border-[#e2d8ce] bg-[#faf8f6] p-3 dark:border-zinc-700 dark:bg-zinc-950/40" aria-label={`${props.investorName} Profit calendar settings`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Profit calendar · {props.investorName}</h3>
        {calendars.data?.length ? <span className="text-[10px] text-gray-500">{calendars.data.length} saved version(s)</span> : null}
      </div>
      {calendars.isPending && <p role="status" className="mt-2 text-[11px] text-gray-500">Loading saved calendar…</p>}
      {calendars.isError && <p role="alert" className="mt-2 text-[11px] text-red-600">Saved calendar could not be loaded.</p>}
      {calendars.data?.length ? <ol className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[10px] text-gray-600 dark:text-gray-300">{calendars.data.map((row) => <li key={row.id}>v{row.version} · from {row.effective_start} · {row.duration_months} months</li>)}</ol> : <p className="mt-1 text-[11px] text-gray-500">No custom calendar yet. The Investor view uses the six-month default from the first Fund credit until configured.</p>}
      {props.canWrite !== false && (
      <form className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-[minmax(0,1fr)_110px_auto] sm:items-end" onSubmit={(event) => { event.preventDefault(); if (!mutation.isPending) mutation.mutate(); }}>
        <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Period start date
          <input type="date" required value={effectiveStart} onChange={(event) => setEffectiveStart(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900" />
        </label>
        <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Duration (months)
          <input type="number" min="1" max="32767" step="1" required value={durationMonths} onChange={(event) => setDurationMonths(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900" />
        </label>
        <button type="submit" disabled={mutation.isPending || calendars.isPending || calendars.isError || !effectiveStart || !/^\d+$/.test(durationMonths)} className="h-9 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black">{mutation.isPending ? 'Saving…' : 'Save calendar'}</button>
      </form>
      )}
      <p className="mt-2 text-[10px] text-gray-500">Updates begin at the open period boundary. The server rejects dates that would overlap a completed period; each saved version remains in history.</p>
      {mutation.isError && <p role="alert" className="mt-2 text-[11px] text-red-600">{mutation.error instanceof Error ? mutation.error.message : 'Calendar update failed.'}</p>}
      {mutation.isSuccess && <p role="status" className="mt-2 text-[11px] text-emerald-700 dark:text-emerald-300">Calendar version {mutation.data.version} saved.</p>}
    </section>
  );
}

function nextCycleMonth(): string {
  const now = new Date();
  const next = new Date(now.getFullYear(), now.getMonth() + 1, 1);
  return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}`;
}

function currentIsoMonth(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

function parseSharePercentage4dp(raw: string): string | null {
  const match = raw.trim().match(/^(\d{1,3})(?:\.(\d+))?$/);
  if (!match) return null;
  const [, whole, frac = ''] = match;
  if (frac.length > 4) return null;
  const padded = frac.padEnd(4, '0');
  const scaled = BigInt(whole) * 10000n + BigInt(padded);
  if (scaled < 0n || scaled > 1000000n) return null;
  return `${BigInt(whole)}.${padded}`;
}

function FundPanel(props: {
  companyId: string; userId: string; investmentOn: boolean;
  credits: Phase5FundCredit[]; returns: Phase5PrincipalReturn[]; investors: Phase5Investor[]; branches: Array<BranchSummary | BranchListItem>;
  branchId: string; onBranch: (value: string) => void; selectedInvestorId: string; onInvestorFilter: (value: string) => void; onAddInvestor: () => void; onEditInvestor: (investor: Phase5Investor) => void; onCredit: (investorId?: string) => void; onEditCredit: (credit: Phase5FundCredit) => void; onCorrectCredit: (credit: Phase5FundCredit) => void; onReturn: (investorId: string) => void;
  page: number; hasPrevious: boolean; hasNext: boolean; onPage: (page: number) => void; returnPage: number; returnHasPrevious: boolean; returnHasNext: boolean; onReturnPage: (page: number) => void; canProfileWrite: boolean; canFundWrite: boolean; canCreditCorrection: boolean; companyAccountant: boolean;
  accounts: AccountingAccount[];
  interimOverview: Phase5InterimOverview | null;
  interimLoading: boolean;
  onInterimRefresh: () => Promise<void>;
}) {
  const [activePage, setActivePage] = useState<'investors' | 'credits' | 'returns' | 'interim'>('investors');
  const [viewMode, setViewMode] = useState<EntityViewMode>('cards');
  const [agreementInvestor, setAgreementInvestor] = useState<Phase5Investor | null>(null);
  const [detailInvestor, setDetailInvestor] = useState<Phase5Investor | null>(null);
  const [interimSection, setInterimSection] = useState<'all' | 'due' | 'plans' | 'history'>('all');
  const [cfgOpen, setCfgOpen] = useState(false);
  const [cfgInvestorId, setCfgInvestorId] = useState('');
  const [cfgAmount, setCfgAmount] = useState('');
  const [cfgMonth, setCfgMonth] = useState(nextCycleMonth);
  const [cfgCycleDay, setCfgCycleDay] = useState('');
  const [payTarget, setPayTarget] = useState<Phase5InterimDueItem | null>(null);
  const [payBranchId, setPayBranchId] = useState('');
  const [payAccountId, setPayAccountId] = useState('');
  const [payAmount, setPayAmount] = useState('');
  const [payEffectiveAt, setPayEffectiveAt] = useState(() => localDateTime());
  const [scheduleTarget, setScheduleTarget] = useState<Phase5InterimDueItem | null>(null);
  const [scheduleActionType, setScheduleActionType] = useState<'SKIP' | 'DELAY' | 'NOTE'>('SKIP');
  const [scheduleNote, setScheduleNote] = useState('');
  const [scheduleDeferredDate, setScheduleDeferredDate] = useState('');
  const [reverseTargetId, setReverseTargetId] = useState<string | null>(null);
  const [reverseReason, setReverseReason] = useState('');

  useEffect(() => {
    if (props.selectedInvestorId) {
      setCfgInvestorId(props.selectedInvestorId);
    } else if (!cfgInvestorId && props.investors.length) {
      setCfgInvestorId(props.investors[0].id);
    }
  }, [props.selectedInvestorId, props.investors, cfgInvestorId]);

  const configureInterimMutation = useMutation({
    mutationFn: () => phase5Api.configureInterim(
      props.companyId, props.userId, cfgInvestorId,
      {
        amount: cfgAmount,
        effective_date: `${cfgMonth}-01`,
        cycle_day: cfgCycleDay.trim() ? Number(cfgCycleDay) : null,
      },
    ),
    onSuccess: async () => {
      setCfgAmount('');
      setCfgCycleDay('');
      setCfgOpen(false);
      await props.onInterimRefresh();
    },
  });

  const payInterimMutation = useMutation({
    mutationFn: () => {
      if (!payTarget) throw new Error('No due item selected.');
      const effectiveAt = payEffectiveAt ? toIso(payEffectiveAt) : new Date().toISOString();
      return phase5Api.createInterimPayment(
        props.companyId, props.userId, payTarget.investor_id,
        { branch_id: payBranchId, account_id: payAccountId, amount: payAmount, effective_at: effectiveAt },
      );
    },
    onSuccess: async () => {
      setPayTarget(null);
      await props.onInterimRefresh();
    },
  });

  const scheduleActionMutation = useMutation({
    mutationFn: () => {
      if (!scheduleTarget) throw new Error('No schedule item selected.');
      return phase5Api.createInterimScheduleAction(
        props.companyId, props.userId, scheduleTarget.investor_id,
        {
          period_month: scheduleTarget.period_month,
          action_type: scheduleActionType,
          note: scheduleNote.trim(),
          deferred_to_date: scheduleActionType === 'DELAY' && scheduleDeferredDate ? scheduleDeferredDate : null,
        },
      );
    },
    onSuccess: async () => {
      setScheduleTarget(null);
      setScheduleNote('');
      setScheduleDeferredDate('');
      await props.onInterimRefresh();
    },
  });

  const reverseInterimMutation = useMutation({
    mutationFn: (payment: { id?: string; payment_id?: string; investor_id: string; branch_id: string; account_id: string }) => {
      const paymentId = payment.id ?? payment.payment_id;
      if (!paymentId) throw new Error('Missing payment id.');
      return phase5Api.reverseInterimPayment(
        props.companyId, props.userId, payment.investor_id, paymentId,
        { branch_id: payment.branch_id, account_id: payment.account_id, reason: reverseReason.trim() },
      );
    },
    onSuccess: async () => {
      setReverseTargetId(null);
      setReverseReason('');
      await props.onInterimRefresh();
    },
  });

  const openPayForm = (item: Phase5InterimDueItem) => {
    payInterimMutation.reset();
    setPayTarget(item);
    setPayBranchId(props.branchId || props.branches[0]?.id || '');
    setPayAccountId(props.accounts[0]?.id || '');
    setPayAmount(item.remaining_amount);
    const nowLocal = localDateTime();
    setPayEffectiveAt(
      nowLocal.slice(0, 7) === item.period_month.slice(0, 7)
        ? nowLocal
        : `${item.period_month}T12:00`,
    );
  };

  const resetInterimModalMutations = () => {
    configureInterimMutation.reset();
    payInterimMutation.reset();
    scheduleActionMutation.reset();
    reverseInterimMutation.reset();
  };

  const dueCount = props.interimOverview?.due_count ?? 0;
  const investorNames = new Map(props.investors.map((row) => [row.id, row.name]));
  const branchNames = new Map(props.branches.map((row) => [row.id, row.name]));
  const pageTabs: Array<{ id: 'investors' | 'credits' | 'returns' | 'interim'; label: string; count: number; alert?: boolean }> = [
    { id: 'investors', label: 'Investors', count: props.investors.length },
    { id: 'credits', label: 'Fund Credits', count: props.credits.length },
    { id: 'returns', label: 'Principal Returns', count: props.returns.length },
    { id: 'interim', label: 'Monthly Interim', count: dueCount, alert: dueCount > 0 },
  ];

  return (
    <>
      {/* Shared Sub-Page Switcher & Filter Bar */}
      <div className="flex flex-col gap-2 border-b border-[#f2ebe5] pb-2 dark:border-zinc-800 lg:flex-row lg:items-center lg:justify-between">
        <div role="tablist" aria-label="Investor Fund sections" className="flex flex-wrap items-center gap-1.5">
          {pageTabs.map((tab) => {
            const selected = activePage === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => setActivePage(tab.id)}
                className={`inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-xs font-bold transition cursor-pointer ${
                  selected
                    ? 'bg-[#18181b] text-white shadow-2xs dark:bg-white dark:text-black'
                    : 'border border-[#e2d8ce] bg-white text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-300 dark:hover:bg-zinc-800'
                }`}
              >
                <span>{tab.label}</span>
                <span className={`rounded-full px-1.5 py-0.2 text-[10px] tabular-nums ${
                  tab.alert && !selected
                    ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
                    : selected
                      ? 'bg-white/20 text-white dark:bg-black/15 dark:text-black'
                      : 'bg-gray-100 text-gray-600 dark:bg-zinc-800 dark:text-gray-400'
                }`}>
                  {tab.count}
                </span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <BranchFilter branches={props.branches} value={props.branchId} onChange={props.onBranch} />
          <select aria-label="Filter by Investor" value={props.selectedInvestorId} onChange={(event) => props.onInvestorFilter(event.target.value)} className="h-9 max-w-[180px] rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white">
            <option value="">All investors</option>{props.investors.map((investor) => <option key={investor.id} value={investor.id}>{investor.name}</option>)}
          </select>
          {activePage === 'investors' && <EntityViewToggle value={viewMode} onChange={setViewMode} />}
          <button type="button" disabled={!props.canProfileWrite} onClick={props.onAddInvestor} className="inline-flex h-9 items-center gap-1 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"><Plus className="h-3.5 w-3.5" /> Add Investor</button>
          <button type="button" disabled={!props.canFundWrite || !props.investors.length} onClick={() => props.onCredit(props.selectedInvestorId)} className="inline-flex h-9 items-center gap-1 rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs font-bold text-gray-800 disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200 cursor-pointer"><Plus className="h-3.5 w-3.5" /> Fund Credit</button>
        </div>
      </div>

      {dueCount > 0 && activePage !== 'interim' && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-950 dark:border-amber-900/70 dark:bg-amber-950/30 dark:text-amber-200">
          <div className="flex items-center gap-2">
            <Bell className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <span>
              <strong>{dueCount} Monthly Interim payout{dueCount > 1 ? 's' : ''} due</strong> ({formatMoney(props.interimOverview?.due_total ?? '0.00')} pending confirmation)
            </span>
          </div>
          <button type="button" onClick={() => { resetInterimModalMutations(); setPayTarget(null); setScheduleTarget(null); setActivePage('interim'); setInterimSection('due'); }} className="h-7 rounded-md bg-[#18181b] px-2.5 text-[11px] font-bold text-white dark:bg-white dark:text-black cursor-pointer">
            Review &amp; Pay
          </button>
        </div>
      )}

      {/* Page 1: Investors */}
      {activePage === 'investors' && (
        <div role="tabpanel" aria-label="Investors" className="space-y-2.5">
          {props.companyAccountant && props.selectedInvestorId ? (
            <ProfitCalendarSettings
              key={props.selectedInvestorId}
              companyId={props.companyId}
              userId={props.userId}
              investorId={props.selectedInvestorId}
              investorName={investorNames.get(props.selectedInvestorId) ?? 'Investor'}
              enabled={props.investmentOn}
            />
          ) : props.companyAccountant && props.investors.length > 0 ? (
            <div className="rounded-xl border border-dashed border-[#e2d8ce] bg-[#faf8f6] px-3 py-2 text-[11px] text-gray-600 dark:border-zinc-800 dark:bg-zinc-900/60 dark:text-gray-300">
              Filter by an investor above or click <strong className="text-gray-900 dark:text-white">Details</strong> on any investor card to manage Profit Calendar, Share Agreements, Portal Access, and Monthly Interim together.
            </div>
          ) : null}
          {props.investors.length ? (
            viewMode === 'cards' ? (
              <div className={ENTITY_CARD_GRID_CLASS}>
                {props.investors.map((investor) => (
                  <div key={investor.id} className="flex flex-col justify-between gap-2 rounded-lg border border-[#e5ddd4] bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-xs font-extrabold text-gray-900 dark:text-white">{investor.name}</div>
                        <div className="mt-0.5 text-[10px] text-gray-400">{investor.is_active ? 'Active' : 'Inactive'}</div>
                      </div>
                      <span className={`shrink-0 rounded-full px-2 py-0.5 text-[9px] font-bold ${investor.is_active ? 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300' : 'border border-gray-200 bg-gray-100 text-gray-500 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-400'}`}>
                        {investor.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5 border-t border-[#f0eae4] pt-2 dark:border-zinc-800">
                      <button type="button" onClick={() => setDetailInvestor(investor)} className="h-7 rounded-md bg-[#18181b] px-2 text-[10px] font-bold text-white dark:bg-white dark:text-black cursor-pointer">Details</button>
                      <button type="button" disabled={!props.canProfileWrite} onClick={() => props.onEditInvestor(investor)} className="h-7 rounded-md border border-[#e2d8ce] px-2 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Edit</button>
                      {props.companyAccountant && props.investmentOn && (
                        <button type="button" onClick={() => setAgreementInvestor(investor)} className="h-7 rounded-md border border-[#e2d8ce] px-2 text-[10px] font-bold dark:border-zinc-700 cursor-pointer">Share Agreement</button>
                      )}
                      <button type="button" disabled={!props.canFundWrite} onClick={() => props.onReturn(investor.id)} className="h-7 rounded-md border border-[#e2d8ce] px-2 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Return principal</button>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <LockedTableShell>
                <table className="w-full border-collapse text-left text-xs">
                  <thead className={LOCKED_TABLE_THEAD_CLASS}>
                    <tr>
                      <th className="px-3.5 py-2">Investor</th>
                      <th className="px-3.5 py-2">Status</th>
                      <th className="px-3.5 py-2 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                    {props.investors.map((investor) => (
                      <tr key={investor.id} className="hover:bg-[var(--theme-primary-subtle)]">
                        <td className="px-3.5 py-2 font-extrabold text-gray-950 dark:text-white">{investor.name}</td>
                        <td className="px-3.5 py-2">
                          <span className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-bold ${investor.is_active ? 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300' : 'border border-gray-200 bg-gray-100 text-gray-500 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-400'}`}>
                            {investor.is_active ? 'Active' : 'Inactive'}
                          </span>
                        </td>
                        <td className="px-3.5 py-2 text-right">
                          <div className="inline-flex flex-wrap justify-end gap-1.5">
                            <button type="button" onClick={() => setDetailInvestor(investor)} className="h-7 rounded-md bg-[#18181b] px-2.5 text-[10px] font-bold text-white dark:bg-white dark:text-black cursor-pointer">Details</button>
                            <button type="button" disabled={!props.canProfileWrite} onClick={() => props.onEditInvestor(investor)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Edit</button>
                            {props.companyAccountant && props.investmentOn && (
                              <button type="button" onClick={() => setAgreementInvestor(investor)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold dark:border-zinc-700 cursor-pointer">Share Agreement</button>
                            )}
                            <button type="button" disabled={!props.canFundWrite} onClick={() => props.onReturn(investor.id)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Return principal</button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </LockedTableShell>
            )
          ) : <Empty>No Investor records are available in this Company.</Empty>}
        </div>
      )}

      {/* Page 2: Fund Credits */}
      {activePage === 'credits' && (
        <div role="tabpanel" aria-label="Fund Credits" className="space-y-2">
          {props.credits.length ? (
            <LockedTableShell
              footer={(props.hasPrevious || props.hasNext) ? <PageControls page={props.page} hasPrevious={props.hasPrevious} hasNext={props.hasNext} onChange={props.onPage} /> : undefined}
            >
              <table className="w-full border-collapse text-left text-xs">
                <thead className={LOCKED_TABLE_THEAD_CLASS}>
                  <tr>
                    <th className="px-3.5 py-2">Investor / Reference</th>
                    <th className="px-3.5 py-2 text-right">Amount</th>
                    <th className="px-3.5 py-2">Branch</th>
                    <th className="px-3.5 py-2">Date</th>
                    <th className="px-3.5 py-2 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                  {props.credits.map((credit) => {
                    const isReversed = Boolean(credit.is_reversed);
                    const committed = credit.committed_amount ?? '0.00';
                    const hasUsed = !isReversed && moneyCents(committed) > 0n;
                    return (
                      <tr key={credit.id} className={`hover:bg-[var(--theme-primary-subtle)] ${isReversed ? 'opacity-65' : ''}`}>
                        <td className="px-3.5 py-2.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-bold text-gray-950 dark:text-white">{investorNames.get(credit.investor_id) ?? 'Investor'}</span>
                            {isReversed && (
                              <span className="rounded-full border border-red-200 bg-red-50 px-2 py-0.5 text-[9px] font-bold uppercase text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
                                Reversed
                              </span>
                            )}
                            {hasUsed && (
                              <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[9px] font-semibold tabular-nums text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300">
                                Used {formatMoney(committed)}
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 text-[10px] text-gray-400">
                            {credit.reference}
                            {credit.account_label ? ` · ${credit.account_label}` : ''}
                          </div>
                          {credit.original_investor_id !== credit.investor_id && (
                            <div className="mt-0.5 text-[10px] text-gray-500">Originally recorded for {investorNames.get(credit.original_investor_id) ?? 'another Investor'}</div>
                          )}
                          {credit.attribution_corrections.length > 0 && (
                            <div className="mt-0.5 text-[10px] text-gray-500">Correction v{credit.correction_version}: {credit.attribution_corrections[credit.attribution_corrections.length - 1]?.reason}</div>
                          )}
                          {credit.amendments && credit.amendments.length > 0 && (
                            <div className="mt-0.5 text-[10px] text-gray-500">
                              Edited v{credit.amendment_version ?? credit.amendments.length}: {credit.amendments[credit.amendments.length - 1]?.reason}
                            </div>
                          )}
                          {credit.reversal && (
                            <div className="mt-0.5 text-[10px] text-red-600 dark:text-red-400">
                              Reversed: {credit.reversal.reason}
                            </div>
                          )}
                          {credit.manual_review_required && (
                            <div role="status" className="mt-1 rounded bg-amber-50 px-2 py-1 text-[10px] leading-4 text-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
                              Linked Vehicle use or principal-return history is unchanged. Accountant review is required; historical Investor calculations are not updated automatically.
                            </div>
                          )}
                        </td>
                        <td className={`whitespace-nowrap px-3.5 py-2.5 text-right font-extrabold tabular-nums ${isReversed ? 'line-through text-gray-400 dark:text-gray-500' : 'text-gray-950 dark:text-white'}`}>{formatMoney(credit.amount)}</td>
                        <td className="whitespace-nowrap px-3.5 py-2.5 text-[11px] text-gray-600 dark:text-gray-300">{branchNames.get(credit.branch_id) ?? 'Branch'}</td>
                        <td className="whitespace-nowrap px-3.5 py-2.5 text-[11px] text-gray-500">{displayDate(credit.effective_at)}</td>
                        <td className="whitespace-nowrap px-3.5 py-2.5 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button type="button" disabled={!props.canFundWrite || isReversed} onClick={() => props.onEditCredit(credit)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Edit</button>
                            <button type="button" disabled={!props.canCreditCorrection || isReversed} onClick={() => props.onCorrectCredit(credit)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Correct Investor</button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </LockedTableShell>
          ) : <Empty>No Fund credits in this view.</Empty>}
        </div>
      )}

      {/* Page 3: Principal Returns */}
      {activePage === 'returns' && (
        <div role="tabpanel" aria-label="Principal Returns" className="space-y-2">
          {props.selectedInvestorId && (
            <div className="flex justify-end">
              <button type="button" disabled={!props.canFundWrite} onClick={() => props.onReturn(props.selectedInvestorId)} className="inline-flex h-8 items-center gap-1 rounded-md border border-[#e2d8ce] bg-white px-3 text-xs font-bold text-gray-800 disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200 cursor-pointer">
                Return principal
              </button>
            </div>
          )}
          {props.returns.length ? (
            <LockedTableShell
              footer={(props.returnHasPrevious || props.returnHasNext) ? <PageControls page={props.returnPage} hasPrevious={props.returnHasPrevious} hasNext={props.returnHasNext} onChange={props.onReturnPage} /> : undefined}
            >
              <table className="w-full border-collapse text-left text-xs">
                <thead className={LOCKED_TABLE_THEAD_CLASS}>
                  <tr>
                    <th className="px-3.5 py-2">Investor / Reference</th>
                    <th className="px-3.5 py-2 text-right">Amount</th>
                    <th className="px-3.5 py-2">Branch</th>
                    <th className="px-3.5 py-2 text-right">Date</th>
                  </tr>
                </thead>
                <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                  {props.returns.map((item) => (
                    <tr key={item.id} className="hover:bg-[var(--theme-primary-subtle)]">
                      <td className="px-3.5 py-2.5">
                        <div className="font-bold text-gray-950 dark:text-white">{investorNames.get(item.investor_id) ?? 'Investor'}</div>
                        <div className="mt-0.5 text-[10px] text-gray-400">{item.reference}</div>
                      </td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-right font-extrabold tabular-nums text-gray-950 dark:text-white">{formatMoney(item.amount)}</td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-[11px] text-gray-600 dark:text-gray-300">{branchNames.get(item.branch_id) ?? 'Branch'}</td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-right text-[11px] text-gray-500">{displayDate(item.effective_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </LockedTableShell>
          ) : <Empty>No principal returns in this view.</Empty>}
        </div>
      )}

      {/* Page 4: Monthly Interim */}
      {activePage === 'interim' && (
        <div role="tabpanel" aria-label="Monthly Interim" className="space-y-3">
          {/* 3 Clickable Section Cards (Inline Filter / Jump — No Pop-up Modals) */}
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
            <button
              type="button"
              aria-pressed={interimSection === 'due'}
              onClick={() => {
                resetInterimModalMutations();
                setPayTarget(null);
                setScheduleTarget(null);
                setInterimSection((prev) => (prev === 'due' ? 'all' : 'due'));
              }}
              className={`flex items-center justify-between gap-3 rounded-2xl border p-3.5 text-left transition hover:shadow-sm cursor-pointer ${
                interimSection === 'due'
                  ? 'border-[var(--theme-primary)] bg-[var(--theme-primary-subtle)]'
                  : dueCount > 0
                    ? 'border-amber-300 bg-amber-50/70 hover:bg-amber-50 dark:border-amber-800 dark:bg-amber-950/25'
                    : 'border-[#e5ddd4] bg-white hover:bg-[#faf8f6] dark:border-zinc-800 dark:bg-zinc-900 dark:hover:bg-zinc-800/70'
              }`}
            >
              <div>
                <div className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Due Monthly Payouts</div>
                <div className={`mt-1 text-base font-extrabold tabular-nums ${dueCount > 0 ? 'text-amber-700 dark:text-amber-300' : 'text-emerald-700 dark:text-emerald-400'}`}>
                  {dueCount > 0 ? formatMoney(props.interimOverview?.due_total ?? '0.00') : 'All caught up'}
                </div>
                <div className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">
                  {dueCount > 0 ? `${dueCount} pending · Pay or Skip below` : 'Schedule & status below'}
                </div>
              </div>
              <span className={`shrink-0 rounded-full px-2.5 py-1 text-xs font-extrabold tabular-nums ${dueCount > 0 ? 'bg-amber-600 text-white' : 'bg-gray-100 text-gray-700 dark:bg-zinc-800 dark:text-gray-300'}`}>
                {dueCount}
              </span>
            </button>

            <button
              type="button"
              aria-pressed={interimSection === 'plans'}
              onClick={() => {
                resetInterimModalMutations();
                setCfgOpen(false);
                setInterimSection((prev) => (prev === 'plans' ? 'all' : 'plans'));
              }}
              className={`flex items-center justify-between gap-3 rounded-2xl border p-3.5 text-left transition hover:shadow-sm cursor-pointer ${
                interimSection === 'plans'
                  ? 'border-[var(--theme-primary)] bg-[var(--theme-primary-subtle)]'
                  : 'border-[#e5ddd4] bg-white hover:bg-[#faf8f6] dark:border-zinc-800 dark:bg-zinc-900 dark:hover:bg-zinc-800/70'
              }`}
            >
              <div>
                <div className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Investor Monthly Plans</div>
                <div className="mt-1 text-base font-extrabold tabular-nums text-gray-900 dark:text-white">
                  {props.interimOverview?.configurations.length ?? 0} / {props.investors.filter((inv) => inv.is_active).length} investors
                </div>
                <div className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">Set or edit monthly amount inline</div>
              </div>
              <span className="shrink-0 rounded-full bg-gray-100 px-2.5 py-1 text-xs font-extrabold text-gray-700 dark:bg-zinc-800 dark:text-gray-300">
                Plans
              </span>
            </button>

            <button
              type="button"
              aria-pressed={interimSection === 'history'}
              onClick={() => {
                resetInterimModalMutations();
                setReverseTargetId(null);
                setReverseReason('');
                setInterimSection((prev) => (prev === 'history' ? 'all' : 'history'));
              }}
              className={`flex items-center justify-between gap-3 rounded-2xl border p-3.5 text-left transition hover:shadow-sm cursor-pointer ${
                interimSection === 'history'
                  ? 'border-[var(--theme-primary)] bg-[var(--theme-primary-subtle)]'
                  : 'border-[#e5ddd4] bg-white hover:bg-[#faf8f6] dark:border-zinc-800 dark:bg-zinc-900 dark:hover:bg-zinc-800/70'
              }`}
            >
              <div>
                <div className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Interim Payment History</div>
                <div className="mt-1 text-base font-extrabold tabular-nums text-gray-900 dark:text-white">
                  {props.interimOverview?.payments.length ?? 0} payout{(props.interimOverview?.payments.length ?? 0) === 1 ? '' : 's'}
                </div>
                <div className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">Confirmed payouts &amp; reversals</div>
              </div>
              <span className="shrink-0 rounded-full bg-gray-100 px-2.5 py-1 text-xs font-extrabold tabular-nums text-gray-700 dark:bg-zinc-800 dark:text-gray-300">
                {props.interimOverview?.payments.length ?? 0}
              </span>
            </button>
          </div>

          {interimSection !== 'all' && (
            <div className="flex items-center justify-between rounded-xl border border-[#e5ddd4] bg-[#faf8f6] px-3 py-1.5 text-[11px] dark:border-zinc-800 dark:bg-zinc-900/60">
              <span className="text-gray-600 dark:text-gray-300">
                Focused on <strong>{interimSection === 'due' ? 'Due Monthly Payouts' : interimSection === 'plans' ? 'Investor Monthly Plans' : 'Interim Payment History'}</strong>
              </span>
              <button type="button" onClick={() => setInterimSection('all')} className="font-bold text-[var(--theme-primary)] hover:underline cursor-pointer">
                Show all 3 sections
              </button>
            </div>
          )}

          {configureInterimMutation.isSuccess && (
            <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-[11px] font-medium text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
              Monthly Interim plan saved and schedule updated.
            </p>
          )}

          {/* Section 1: Due Monthly Payouts Inline */}
          {(interimSection === 'all' || interimSection === 'due') && (
            <section aria-label="Due Monthly Payouts" className="space-y-2.5 rounded-2xl border border-[#e5ddd4] bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-950/60">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#f2ebe5] pb-2 dark:border-zinc-800">
                <div>
                  <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Due Monthly Payouts ({dueCount})</h3>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">Confirm and pay monthly interim advances that have reached their due month.</p>
                </div>
              </div>
              {payTarget && (
                <form
                  className="grid grid-cols-1 gap-2 rounded-xl border border-amber-300 bg-amber-50/70 p-3 dark:border-amber-800 dark:bg-amber-950/20 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_120px_170px_auto] sm:items-end"
                  onSubmit={(event) => { event.preventDefault(); if (!payInterimMutation.isPending) payInterimMutation.mutate(); }}
                >
                  <div className="sm:col-span-5 flex items-center justify-between text-xs font-bold text-gray-900 dark:text-white">
                    <span>Pay Monthly Interim · {payTarget.investor_name} · {payTarget.period_label} (Due: {formatMoney(payTarget.remaining_amount)})</span>
                    <button type="button" onClick={() => { payInterimMutation.reset(); setPayTarget(null); }} className="text-[11px] text-gray-500 hover:text-gray-800 cursor-pointer">Cancel</button>
                  </div>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Branch
                    <select value={payBranchId} onChange={(event) => setPayBranchId(event.target.value)} required className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900">
                      {props.branches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
                    </select>
                  </label>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Cash / Bank Account
                    <select value={payAccountId} onChange={(event) => setPayAccountId(event.target.value)} required className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900">
                      {props.accounts.map((acc) => <option key={acc.id} value={acc.id}>{acc.label}</option>)}
                    </select>
                  </label>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Amount (₹)
                    <input type="number" min="0.01" max={payTarget.remaining_amount} step="0.01" inputMode="decimal" required value={payAmount} onChange={(event) => setPayAmount(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900" />
                  </label>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Effective Date &amp; Time
                    <input type="datetime-local" required value={payEffectiveAt} onChange={(event) => setPayEffectiveAt(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900" />
                  </label>
                  <button type="submit" disabled={payInterimMutation.isPending || !payBranchId || !payAccountId || !payAmount || !payEffectiveAt} className="h-9 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer">
                    {payInterimMutation.isPending ? 'Paying…' : 'Confirm & Pay'}
                  </button>
                  {payInterimMutation.isError && <p role="alert" className="sm:col-span-5 text-[11px] text-red-600">{payInterimMutation.error instanceof Error ? payInterimMutation.error.message : 'Payment failed.'}</p>}
                </form>
              )}
              {scheduleTarget && (
                <form
                  className="grid grid-cols-1 gap-2 rounded-xl border border-[#e2d8ce] bg-[#faf8f6] p-3 dark:border-zinc-700 dark:bg-zinc-900 sm:grid-cols-[120px_minmax(0,1fr)_140px_auto] sm:items-end"
                  onSubmit={(event) => { event.preventDefault(); if (!scheduleActionMutation.isPending) scheduleActionMutation.mutate(); }}
                >
                  <div className="sm:col-span-4 flex items-center justify-between text-xs font-bold text-gray-900 dark:text-white">
                    <span>Schedule Action · {scheduleTarget.investor_name} · {scheduleTarget.period_label}</span>
                    <button type="button" onClick={() => { scheduleActionMutation.reset(); setScheduleTarget(null); }} className="text-[11px] text-gray-500 hover:text-gray-800 cursor-pointer">Cancel</button>
                  </div>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Action
                    <select value={scheduleActionType} onChange={(e) => setScheduleActionType(e.target.value as 'SKIP' | 'DELAY' | 'NOTE')} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950">
                      <option value="SKIP">Skip month</option>
                      <option value="DELAY">Delay</option>
                      <option value="NOTE">Note</option>
                    </select>
                  </label>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Note / Reason
                    <input required minLength={3} maxLength={500} value={scheduleNote} onChange={(e) => setScheduleNote(e.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950" />
                  </label>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Deferred Date
                    <input type="date" required={scheduleActionType === 'DELAY'} disabled={scheduleActionType !== 'DELAY'} value={scheduleDeferredDate} onChange={(e) => setScheduleDeferredDate(e.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-950" />
                  </label>
                  <button type="submit" disabled={scheduleActionMutation.isPending || scheduleNote.trim().length < 3} className="h-9 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer">
                    {scheduleActionMutation.isPending ? 'Saving…' : 'Save'}
                  </button>
                  {scheduleActionMutation.isError && <p role="alert" className="sm:col-span-4 text-[11px] text-red-600">{scheduleActionMutation.error instanceof Error ? scheduleActionMutation.error.message : 'Action failed.'}</p>}
                </form>
              )}
              {props.interimLoading ? (
                <p role="status" className="text-xs text-gray-500">Loading monthly interim schedule…</p>
              ) : props.interimOverview?.due_items.length ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {props.interimOverview.due_items.map((item) => (
                    <div key={`${item.investor_id}-${item.period_month}`} className="flex flex-col justify-between gap-2 rounded-xl border border-amber-200 bg-white p-3 dark:border-amber-900/60 dark:bg-zinc-900">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="truncate text-xs font-extrabold text-gray-900 dark:text-white">{item.investor_name}</div>
                          <div className="mt-0.5 text-[11px] font-semibold text-amber-700 dark:text-amber-300">
                            {item.period_label}{item.due_date ? ` · Due ${item.due_date}` : ''}
                          </div>
                          {item.schedule_note && (
                            <div className="mt-0.5 text-[10px] text-gray-500">{item.schedule_status}: {item.schedule_note}</div>
                          )}
                        </div>
                        <span className="shrink-0 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
                          Due {formatMoney(item.remaining_amount)}
                        </span>
                      </div>
                      <div className="flex items-center justify-between gap-2 border-t border-[#f0eae4] pt-2 text-[10px] text-gray-500 dark:border-zinc-800">
                        <span>Plan: {formatMoney(item.configured_amount)} · Paid: {formatMoney(item.paid_amount)}</span>
                        <div className="flex items-center gap-1.5">
                          {props.companyAccountant && props.canProfileWrite && (
                            <button
                              type="button"
                              onClick={() => { scheduleActionMutation.reset(); setScheduleTarget(item); setScheduleActionType('SKIP'); setScheduleNote(''); setScheduleDeferredDate(''); }}
                              className="h-7 rounded-md border border-[#e2d8ce] px-2 text-[10px] font-bold text-gray-700 dark:border-zinc-700 dark:text-gray-300 cursor-pointer"
                            >
                              Skip / Note
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={!props.canFundWrite || !props.accounts.length}
                            onClick={() => openPayForm(item)}
                            className="h-7 rounded-md bg-[#18181b] px-2.5 text-[10px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                          >
                            Pay Interim
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <Empty>No Monthly Interim payments are due right now.</Empty>
              )}
            </section>
          )}

          {/* Section 2: Investor Monthly Plans Inline */}
          {(interimSection === 'all' || interimSection === 'plans') && (
            <section aria-label="Investor Monthly Plans" className="space-y-2.5 rounded-2xl border border-[#e5ddd4] bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-950/60">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#f2ebe5] pb-2 dark:border-zinc-800">
                <div>
                  <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Investor Monthly Plans</h3>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">Configure fixed monthly INR advances for each active investor.</p>
                </div>
                {props.companyAccountant && props.canProfileWrite && (
                  <button
                    type="button"
                    onClick={() => { configureInterimMutation.reset(); setCfgOpen((open) => !open); }}
                    className="inline-flex h-8 items-center gap-1 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white dark:bg-white dark:text-black cursor-pointer"
                  >
                    <Plus className="h-3.5 w-3.5" /> {cfgOpen ? 'Close Form' : 'Set Monthly Amount'}
                  </button>
                )}
              </div>
              {cfgOpen && props.companyAccountant && props.canProfileWrite && (
                <form
                  className="grid grid-cols-1 gap-2 rounded-xl border border-[#e2d8ce] bg-[#faf8f6] p-3 dark:border-zinc-700 dark:bg-zinc-900 sm:grid-cols-[minmax(0,1fr)_130px_140px_90px_auto] sm:items-end"
                  onSubmit={(event) => { event.preventDefault(); if (!configureInterimMutation.isPending) configureInterimMutation.mutate(); }}
                >
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Investor
                    <select value={cfgInvestorId} onChange={(event) => setCfgInvestorId(event.target.value)} required className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950">
                      {props.investors.filter((inv) => inv.is_active).map((inv) => <option key={inv.id} value={inv.id}>{inv.name}</option>)}
                    </select>
                  </label>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Monthly Amount (₹)
                    <input type="number" min="0.01" step="0.01" inputMode="decimal" required placeholder="1000.00" value={cfgAmount} onChange={(event) => setCfgAmount(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950" />
                  </label>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Starting Month
                    <input type="month" required value={cfgMonth} onChange={(event) => setCfgMonth(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950" />
                  </label>
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Cycle Day
                    <input type="number" min="1" max="31" step="1" placeholder="1-31" value={cfgCycleDay} onChange={(event) => setCfgCycleDay(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950" />
                  </label>
                  <button type="submit" disabled={configureInterimMutation.isPending || !cfgInvestorId || !cfgAmount || !cfgMonth} className="h-9 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer">
                    {configureInterimMutation.isPending ? 'Saving…' : 'Save Plan'}
                  </button>
                  {configureInterimMutation.isError && <p role="alert" className="sm:col-span-5 text-[11px] text-red-600">{configureInterimMutation.error instanceof Error ? configureInterimMutation.error.message : 'Failed to save Monthly Interim configuration.'}</p>}
                </form>
              )}
              {props.investors.filter((inv) => inv.is_active).length ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {props.investors.filter((inv) => inv.is_active).map((inv) => {
                    const cfg = props.interimOverview?.configurations.find((c) => c.investor_id === inv.id);
                    return (
                      <div key={inv.id} className="flex items-center justify-between gap-2 rounded-xl border border-[#e5ddd4] bg-white px-3 py-2.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <div className="min-w-0">
                          <div className="truncate text-xs font-extrabold text-gray-900 dark:text-white">{inv.name}</div>
                          <div className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">
                            {cfg ? `${formatMoney(cfg.amount)} / month (from ${cfg.effective_date}${cfg.cycle_day ? ` · Day ${cfg.cycle_day}` : ''})` : 'Not configured'}
                          </div>
                        </div>
                        {props.companyAccountant && props.canProfileWrite && (
                          <button
                            type="button"
                            onClick={() => { configureInterimMutation.reset(); setCfgInvestorId(inv.id); setCfgAmount(cfg?.amount ?? ''); setCfgMonth(cfg ? nextCycleMonth() : currentIsoMonth()); setCfgCycleDay(cfg?.cycle_day ? String(cfg.cycle_day) : ''); setCfgOpen(true); }}
                            className="shrink-0 rounded-lg border border-[#e2d8ce] px-2.5 py-1 text-[10px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-300 dark:hover:bg-zinc-800 cursor-pointer"
                          >
                            {cfg ? 'Edit' : 'Set Amount'}
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : <Empty>No active investors found.</Empty>}
            </section>
          )}

          {/* Section 3: Interim Payment History Inline */}
          {(interimSection === 'all' || interimSection === 'history') && (
            <section aria-label="Interim Payment History" className="space-y-2.5 rounded-2xl border border-[#e5ddd4] bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-950/60">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#f2ebe5] pb-2 dark:border-zinc-800">
                <div>
                  <h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Interim Payment History</h3>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">Immutable history of confirmed monthly interim payouts.</p>
                </div>
              </div>
              {props.interimOverview?.payments.length ? (
                <div className="space-y-2">
                  <LockedTableShell>
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className={LOCKED_TABLE_THEAD_CLASS}>
                        <tr>
                          <th className="px-3.5 py-2">Investor</th>
                          <th className="px-3.5 py-2">Month</th>
                          <th className="px-3.5 py-2">Branch / Account</th>
                          <th className="px-3.5 py-2 text-right">Amount</th>
                          <th className="px-3.5 py-2 text-right">Date</th>
                          <th className="px-3.5 py-2 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                        {props.interimOverview.payments.map((item) => {
                          const paymentId = item.id ?? item.payment_id ?? '';
                          return (
                            <tr key={paymentId} className="hover:bg-[var(--theme-primary-subtle)]">
                              <td className="px-3.5 py-2.5 font-bold text-gray-950 dark:text-white">{item.investor_name}</td>
                              <td className="whitespace-nowrap px-3.5 py-2.5 text-[11px] text-gray-600 dark:text-gray-300">{item.period_month.slice(0, 7)}</td>
                              <td className="whitespace-nowrap px-3.5 py-2.5 text-[11px] text-gray-600 dark:text-gray-300">{item.branch_name} · {item.account_name}</td>
                              <td className="whitespace-nowrap px-3.5 py-2.5 text-right font-extrabold tabular-nums text-gray-950 dark:text-white">{formatMoney(item.amount)}</td>
                              <td className="whitespace-nowrap px-3.5 py-2.5 text-right text-[11px] text-gray-500">{displayDate(item.effective_at)}</td>
                              <td className="whitespace-nowrap px-3.5 py-2.5 text-right text-[11px]">
                                {item.is_reversed ? (
                                  <span className="rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-bold text-red-700 dark:bg-red-950/30 dark:text-red-300">Reversed</span>
                                ) : props.canFundWrite && paymentId ? (
                                  <button
                                    type="button"
                                    onClick={() => { reverseInterimMutation.reset(); setReverseTargetId(paymentId); setReverseReason(''); }}
                                    className="rounded border border-red-200 px-2 py-0.5 text-[10px] font-bold text-red-700 hover:bg-red-50 dark:border-red-900 dark:text-red-300 cursor-pointer"
                                  >
                                    Reverse
                                  </button>
                                ) : '—'}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </LockedTableShell>
                  {reverseTargetId && (() => {
                    const target = props.interimOverview?.payments.find((p) => (p.id ?? p.payment_id) === reverseTargetId);
                    if (!target) return null;
                    return (
                      <form
                        className="flex flex-wrap items-end gap-2 rounded-xl border border-red-200 bg-red-50/50 p-3 dark:border-red-900 dark:bg-red-950/20"
                        onSubmit={(e) => { e.preventDefault(); if (!reverseInterimMutation.isPending) reverseInterimMutation.mutate(target); }}
                      >
                        <label className="min-w-48 flex-1 text-[10px] font-bold text-gray-700 dark:text-gray-200">
                          Reversal reason ({target.investor_name} · {target.period_month.slice(0, 7)})
                          <input required minLength={3} maxLength={500} value={reverseReason} onChange={(e) => setReverseReason(e.target.value)} className="mt-1 h-8 w-full rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900" />
                        </label>
                        <button type="submit" disabled={reverseInterimMutation.isPending || reverseReason.trim().length < 3} className="h-8 rounded-lg bg-red-700 px-3 text-xs font-bold text-white disabled:opacity-50 cursor-pointer">
                          {reverseInterimMutation.isPending ? 'Reversing…' : 'Confirm Reversal'}
                        </button>
                        <button type="button" onClick={() => { reverseInterimMutation.reset(); setReverseTargetId(null); }} className="h-8 rounded-lg border border-gray-300 px-2.5 text-xs font-bold cursor-pointer">Cancel</button>
                        {reverseInterimMutation.isError && <p role="alert" className="w-full text-[11px] text-red-600">{reverseInterimMutation.error instanceof Error ? reverseInterimMutation.error.message : 'Reversal failed.'}</p>}
                      </form>
                    );
                  })()}
                </div>
              ) : <Empty>No Monthly Interim payments recorded yet.</Empty>}
            </section>
          )}
        </div>
      )}

      {agreementInvestor && (
        <ShareAgreementModal
          companyId={props.companyId}
          userId={props.userId}
          investor={agreementInvestor}
          onClose={() => setAgreementInvestor(null)}
        />
      )}
      {detailInvestor && (
        <InvestorDetailDrawer
          companyId={props.companyId}
          userId={props.userId}
          investor={detailInvestor}
          investmentOn={props.investmentOn}
          companyAccountant={props.companyAccountant}
          canProfileWrite={props.canProfileWrite}
          canFundWrite={props.canFundWrite}
          onClose={() => setDetailInvestor(null)}
          onEditInvestor={props.onEditInvestor}
          onShareAgreement={(inv) => setAgreementInvestor(inv)}
          onReturnPrincipal={props.onReturn}
          onOpenInterim={(investorId) => {
            props.onInvestorFilter(investorId);
            resetInterimModalMutations();
            setPayTarget(null);
            setScheduleTarget(null);
            setActivePage('interim');
            setInterimSection('all');
          }}
        />
      )}
      {!props.companyAccountant && <Notice>Branch view shows only Fund records and available amounts within your authorized Branch scope.</Notice>}
      {!props.canProfileWrite && <Notice tone="info">Investment is OFF. Existing records remain readable; new Investor or Fund changes are disabled.</Notice>}
      {props.canProfileWrite && !props.canFundWrite && <Notice tone="info">Accounting is OFF. Investor profiles remain available, while Fund credits and principal returns are disabled.</Notice>}
    </>
  );
}

function VehiclePanel(props: {
  companyName?: string;
  onViewWorkers?: (vehicle: Phase5Vehicle) => void;
  onCapitalRecovery: () => void;
  onPrincipalRefundReview: () => void;
  onOpenGarageJobs?: () => void;
  routeKey: 'Stock / Investor' | 'Sold Vehicles' | 'Running Capital'; vehicles: Phase5Vehicle[]; selectedVehicle: Phase5Vehicle | null; purchase: Phase5Purchase | null; expenses: Phase5Expense[]; sale: Phase5Sale | null; financialPosition: VehicleFinancialPosition | null;
  reversedSales?: Phase5Sale[];
  investorOverdraftAmount?: string | null;
  onApplyProfitToOverdraft?: (resultConfirmationId: string, suggestedMax: string) => void;
  canConfirmResult: boolean; confirmingResult: boolean; resultConfirmationError: string | null; onConfirmResult: (reason: string, loss?: ConfirmedLossAllocation) => void;
  canEndResponsibility?: boolean; endingResponsibility?: boolean; endResponsibilityError?: string | null; onEndResponsibility?: (reason: string) => Promise<unknown>;
  canPayInvestorProfit: boolean; onPayInvestorProfit: (resultConfirmationId: string) => void;
  canCreateInvestorLossOffset: boolean; lossOffsetOptions: InvestorProfitLossOffsetOptions | null; lossOffsetOptionsLoading: boolean; lossOffsetOptionsError: string | null; creatingInvestorLossOffset: boolean; investorLossOffsetError: string | null;
  onCreateInvestorLossOffset: (lossResultId: string, profitResultId: string, amount: string, reason: string) => Promise<unknown>;
  branches: Array<BranchSummary | BranchListItem>; branchId: string; investors: Phase5Investor[]; investorId: string; hasWorkersOnly?: boolean; workerDate?: string; onWorkerDate?: (value: string) => void; onToggleHasWorkers?: () => void; onInvestor: (value: string) => void; search: string; onSearch: (value: string) => void; onBranch: (value: string) => void; onSelectVehicle: (vehicle: Phase5Vehicle) => void;
  onAddVehicle: () => void; onEditVehicle: (vehicle: Phase5Vehicle) => void; onDeactivateVehicle: (vehicle: Phase5Vehicle) => void; onReassignInvestor: (vehicle: Phase5Vehicle) => void; onPurchase: (vehicle: Phase5Vehicle) => void; onPurchaseReverse: (purchase: Phase5Purchase) => void; onAddExpense: (vehicle: Phase5Vehicle) => void; onPurchasePayment: (purchase: Phase5Purchase) => void; onPrintSellerReceipt?: () => void; onPurchaseRefund: (purchase: Phase5Purchase) => void; onPurchaseCorrection: (purchase: Phase5Purchase) => void;
  onExpensePayment: (expense: Phase5Expense) => void; onExpenseRefund: (expense: Phase5Expense) => void; onExpenseCorrection: (expense: Phase5Expense) => void; onExpenseReverse: (expense: Phase5Expense) => void; onExpenseSupplierReturn: (expense: Phase5Expense) => void; onSale: (vehicle: Phase5Vehicle) => void; onSaleReceipt: (sale: Phase5Sale) => void; onSaleRefund: (sale: Phase5Sale) => void; onSaleCorrection: (sale: Phase5Sale) => void; onSaleHandover: (sale: Phase5Sale) => void; onSaleReverse: (sale: Phase5Sale) => void; onMove: (vehicle: Phase5Vehicle) => void;
  page: number; hasPrevious: boolean; hasNext: boolean; onPage: (page: number) => void; loading: boolean; canVehicleWrite: boolean; canAccountingWrite: boolean; canInvestmentWrite: boolean; companyAccountant: boolean; detailLoading: boolean;
  detailPage: number; detailHasPrevious: boolean; detailHasNext: boolean; onDetailPage: (page: number) => void; expenseRunningCapitalTotal?: string;
  highlightAction?: 'capital_recovery' | 'result_confirmation' | 'refund_review' | null;
  onClearHighlightAction?: () => void;
}) {
  const { currentCompany, user } = useAuth();
  const capRecoveryBtnRef = useRef<HTMLButtonElement | null>(null);
  const refundReviewBtnRef = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (!props.selectedVehicle || !props.financialPosition) return;
    if (props.highlightAction === 'capital_recovery' && capRecoveryBtnRef.current) {
      capRecoveryBtnRef.current.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
      capRecoveryBtnRef.current.focus?.({ preventScroll: true });
    } else if (props.highlightAction === 'refund_review' && refundReviewBtnRef.current) {
      refundReviewBtnRef.current.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
      refundReviewBtnRef.current.focus?.({ preventScroll: true });
    }
  }, [props.selectedVehicle, props.financialPosition, props.highlightAction]);
  const runningView = props.routeKey === 'Running Capital';
  const hideRegisterButton = runningView || props.routeKey === 'Sold Vehicles';
  const [viewMode, setViewMode] = useState<EntityViewMode>('cards');
  const [vehiclePrintOpen, setVehiclePrintOpen] = useState(false);
  const [mobileFilterOpen, setMobileFilterOpen] = useState(false);
  const hasActiveFilter = Boolean(props.branchId || props.investorId || props.hasWorkersOnly);
  return (
    <>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-1 flex-wrap items-center gap-2">
          <label className="relative w-full min-w-[160px] flex-1 sm:max-w-xs"><span className="sr-only">Search vehicles</span><input value={props.search} onChange={(event) => props.onSearch(event.target.value)} placeholder="Search registration or model" className="h-9 w-full rounded-full border border-white/85 bg-white/75 px-4 text-xs shadow-[inset_0_1px_1.5px_rgba(255,255,255,0.95),0_4px_14px_rgba(15,23,42,0.06)] backdrop-blur-2xl outline-none focus:border-[var(--theme-primary)] dark:border-white/15 dark:bg-zinc-950/70 dark:text-white sm:rounded-lg sm:border-[#e2d8ce] sm:bg-white sm:shadow-none sm:backdrop-blur-none" /></label>
          <div className="hidden items-center gap-2 sm:flex sm:w-auto">
            <BranchFilter branches={props.branches} value={props.branchId} onChange={props.onBranch} />
            <InvestorFilter investors={props.investors} value={props.investorId} onChange={props.onInvestor} />
            {props.onToggleHasWorkers && (
              <div className="inline-flex items-center gap-1">
                <button
                  type="button"
                  aria-pressed={Boolean(props.hasWorkersOnly)}
                  onClick={props.onToggleHasWorkers}
                  className={`inline-flex h-9 items-center gap-1 rounded-lg border px-2.5 text-xs font-bold transition cursor-pointer whitespace-nowrap ${
                    props.hasWorkersOnly
                      ? 'border-[#18181b] bg-[#18181b] text-white dark:border-white dark:bg-white dark:text-black'
                      : 'border-[#e2d8ce] bg-white text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white'
                  }`}
                >
                  <Users className="h-3.5 w-3.5" />
                  <span>Workers Added</span>
                </button>
                {props.hasWorkersOnly && props.onWorkerDate && (
                  <>
                    <input
                      type="date"
                      aria-label="Worker date"
                      value={props.workerDate ?? ''}
                      max={istDateString()}
                      onChange={(e) => props.onWorkerDate?.(e.target.value)}
                      className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs font-semibold text-gray-800 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                    />
                    {props.workerDate && (
                      <button
                        type="button"
                        onClick={() => props.onWorkerDate?.('')}
                        className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2 text-[11px] font-bold text-gray-600 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-300 cursor-pointer whitespace-nowrap"
                      >
                        All days
                      </button>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        </div>
        <div className="hidden items-center gap-2 sm:flex sm:flex-wrap">
          <EntityViewToggle value={viewMode} onChange={setViewMode} />
          {!hideRegisterButton && <button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite} onClick={props.onAddVehicle} className="inline-flex h-9 items-center justify-center gap-1 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"><Plus className="h-3.5 w-3.5" /> Register Vehicle</button>}
        </div>
      </div>

      {/* Mobile bottom-right floating glass Filter (above) + Register (below) buttons */}
      <div className="fixed bottom-[calc(4.75rem+env(safe-area-inset-bottom))] right-3 z-40 flex flex-col items-end gap-2.5 sm:hidden">
        {(props.branches.length > 1 || props.investors.length > 0 || Boolean(props.onToggleHasWorkers)) && (
          <div className="relative">
            {mobileFilterOpen && (
              <>
                <div
                  className="fixed inset-0 z-30"
                  aria-hidden="true"
                  onClick={() => setMobileFilterOpen(false)}
                />
                <div
                  role="menu"
                  aria-label="Filter vehicles"
                  className="absolute bottom-full right-0 z-40 mb-2.5 w-max min-w-[210px] max-w-[82vw] max-h-64 overflow-y-auto overscroll-contain rounded-2xl border-[1.5px] border-white/95 bg-white/90 p-2 shadow-[inset_0_1.5px_2px_rgba(255,255,255,0.95),0_16px_44px_rgba(15,23,42,0.2)] backdrop-blur-2xl dark:border-white/15 dark:bg-zinc-900/92"
                >
                  {props.branches.length > 1 && (
                    <div className="mb-2 border-b border-[#e5ddd4]/60 pb-2 dark:border-white/10">
                      <span className="block px-2.5 pb-1 text-[10px] font-bold uppercase tracking-wide text-gray-400">Branch</span>
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => { props.onBranch(''); setMobileFilterOpen(false); }}
                        className={`flex min-h-9 w-full items-center justify-between gap-3 rounded-xl px-2.5 py-1.5 text-left text-xs transition cursor-pointer ${!props.branchId ? 'bg-[var(--theme-primary-soft)] font-bold text-[var(--theme-primary)]' : 'text-gray-800 hover:bg-gray-100/80 dark:text-gray-100 dark:hover:bg-zinc-800'}`}
                      >
                        <span className="whitespace-nowrap">All Branches</span>
                      </button>
                      {props.branches.map((branch) => (
                        <button
                          key={branch.id}
                          type="button"
                          role="menuitem"
                          onClick={() => { props.onBranch(branch.id); setMobileFilterOpen(false); }}
                          className={`flex min-h-9 w-full items-center justify-between gap-3 rounded-xl px-2.5 py-1.5 text-left text-xs transition cursor-pointer ${props.branchId === branch.id ? 'bg-[var(--theme-primary-soft)] font-bold text-[var(--theme-primary)]' : 'text-gray-800 hover:bg-gray-100/80 dark:text-gray-100 dark:hover:bg-zinc-800'}`}
                        >
                          <span className="break-words">{branch.name}</span>
                        </button>
                      ))}
                    </div>
                  )}
                  {props.investors.length > 0 && (
                    <div>
                      <span className="block px-2.5 pb-1 text-[10px] font-bold uppercase tracking-wide text-gray-400">Investor</span>
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => { props.onInvestor(''); setMobileFilterOpen(false); }}
                        className={`flex min-h-9 w-full items-center justify-between gap-3 rounded-xl px-2.5 py-1.5 text-left text-xs transition cursor-pointer ${!props.investorId ? 'bg-[var(--theme-primary-soft)] font-bold text-[var(--theme-primary)]' : 'text-gray-800 hover:bg-gray-100/80 dark:text-gray-100 dark:hover:bg-zinc-800'}`}
                      >
                        <span className="whitespace-nowrap">All Investors</span>
                      </button>
                      {props.investors.map((investor) => (
                        <button
                          key={investor.id}
                          type="button"
                          role="menuitem"
                          onClick={() => { props.onInvestor(investor.id); setMobileFilterOpen(false); }}
                          className={`flex min-h-9 w-full items-center justify-between gap-3 rounded-xl px-2.5 py-1.5 text-left text-xs transition cursor-pointer ${props.investorId === investor.id ? 'bg-[var(--theme-primary-soft)] font-bold text-[var(--theme-primary)]' : 'text-gray-800 hover:bg-gray-100/80 dark:text-gray-100 dark:hover:bg-zinc-800'}`}
                        >
                          <span className="break-words">{investor.name}</span>
                        </button>
                      ))}
                    </div>
                  )}
                  {props.onToggleHasWorkers && (
                    <div className="mt-2 space-y-1.5 border-t border-[#e5ddd4]/60 pt-2 dark:border-white/10">
                      <button
                        type="button"
                        role="menuitemcheckbox"
                        aria-checked={Boolean(props.hasWorkersOnly)}
                        onClick={() => { props.onToggleHasWorkers?.(); if (props.hasWorkersOnly) setMobileFilterOpen(false); }}
                        className={`flex min-h-9 w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-left text-xs transition cursor-pointer ${props.hasWorkersOnly ? 'bg-[var(--theme-primary-soft)] font-bold text-[var(--theme-primary)]' : 'text-gray-800 hover:bg-gray-100/80 dark:text-gray-100 dark:hover:bg-zinc-800'}`}
                      >
                        <Users className="h-3.5 w-3.5 shrink-0" />
                        <span className="whitespace-nowrap">Workers Added</span>
                      </button>
                      {props.hasWorkersOnly && props.onWorkerDate && (
                        <div className="flex items-center gap-1.5 px-1">
                          <input
                            type="date"
                            aria-label="Worker date"
                            value={props.workerDate ?? ''}
                            max={istDateString()}
                            onChange={(e) => props.onWorkerDate?.(e.target.value)}
                            className="h-8 flex-1 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs font-semibold text-gray-800 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                          />
                          {props.workerDate && (
                            <button
                              type="button"
                              onClick={() => props.onWorkerDate?.('')}
                              className="h-8 rounded-lg border border-[#e2d8ce] bg-white px-2 text-[10px] font-bold text-gray-600 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-300 cursor-pointer"
                            >
                              All
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </>
            )}
            <button
              type="button"
              aria-label="Filter vehicles"
              aria-expanded={mobileFilterOpen}
              onClick={() => setMobileFilterOpen((open) => !open)}
              className="relative z-40 flex h-12 w-12 items-center justify-center rounded-full border-[1.5px] border-white/95 bg-white/75 text-gray-800 shadow-[inset_0_1.5px_2px_rgba(255,255,255,0.95),0_8px_24px_rgba(15,23,42,0.16)] backdrop-blur-2xl transition active:scale-95 dark:border-white/20 dark:bg-zinc-900/80 dark:text-white cursor-pointer"
            >
              <SlidersHorizontal className="h-5 w-5" />
              {hasActiveFilter && <span className="absolute right-2.5 top-2.5 h-2 w-2 rounded-full bg-[var(--theme-primary)] ring-2 ring-white dark:ring-zinc-900" />}
            </button>
          </div>
        )}
        {!hideRegisterButton && (
          <button
            type="button"
            aria-label="Register vehicle"
            disabled={!props.canVehicleWrite || !props.canAccountingWrite}
            onClick={props.onAddVehicle}
            className="flex h-12 w-12 items-center justify-center rounded-full bg-[#18181b] text-white shadow-[0_8px_24px_rgba(15,23,42,0.28)] transition active:scale-95 disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
          >
            <Plus className="h-5 w-5" />
          </button>
        )}
      </div>
      <div>
        {props.loading ? <div role="status" className="rounded-xl border border-[#eee6de] bg-white p-5 text-center text-xs text-gray-500 dark:border-zinc-800 dark:bg-zinc-900">Loading vehicle records…</div> : props.vehicles.length ? (
          viewMode === 'cards' ? (
            <div className={ENTITY_CARD_GRID_CLASS}>
              {props.vehicles.map((vehicle) => <div key={vehicle.id} className="flex h-full flex-col justify-between rounded-lg border border-[#e5ddd4] bg-white p-2.5 shadow-2xs transition hover:border-[#dfd4c8] hover:shadow-md dark:border-zinc-800 dark:bg-zinc-950/60 dark:hover:border-zinc-700">
                <button type="button" onClick={() => props.onSelectVehicle(vehicle)} className="group flex flex-1 flex-col text-left cursor-pointer">
                  <div className="flex w-full flex-wrap items-center justify-between gap-1 pb-1.5">
                    <span className="rounded-full border border-[#e5ddd4] bg-[#faf7f4] px-2 py-0.5 text-[9px] font-bold text-gray-800 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-100">
                      {vehicle.is_sold ? (vehicle.sale_payment_status === 'PAID' ? 'Sold' : 'Advanced') : 'Active Stock'}
                    </span>
                    {vehicle.is_sold && (
                      <div className="flex flex-wrap items-center gap-1">
                        {vehicle.sale_payment_status && <SalePaymentBadge status={vehicle.sale_payment_status} />}
                        {vehicle.is_handed_over === false && <HandoverStatusBadge isHandedOver={false} />}
                      </div>
                    )}
                  </div>

                  <div className="flex w-full items-center justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-xs font-extrabold tracking-tight text-gray-950 dark:text-white">{vehicle.registration}</div>
                      <div className="mt-0.5 truncate text-[11px] font-semibold text-gray-700 dark:text-gray-300">{vehicle.model}</div>
                      <div className="mt-0.5 truncate text-[10px] text-gray-500 dark:text-gray-400">
                        {vehicle.branch_name} · {vehicle.is_sold ? (vehicle.sale_payment_status === 'PAID' ? 'Sold (Paid)' : 'Advanced') : 'Active stock'}
                      </div>
                      {!vehicle.image_url && !vehicle.is_sold && vehicle.expected_selling_price && (
                        <div className="mt-1 inline-flex items-center rounded-md border border-indigo-200/80 bg-indigo-50/80 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-800 dark:border-indigo-800/60 dark:bg-indigo-950/40 dark:text-indigo-200">
                          Asking {formatMoney(vehicle.expected_selling_price)}
                        </div>
                      )}
                    </div>
                    {vehicle.image_url && (
                      <VehicleImageSlot
                        imageUrl={vehicle.image_url}
                        alt={`${vehicle.registration} ${vehicle.model}`}
                        size="thumbnail"
                        enableLightbox
                        lightboxCaption={
                          !vehicle.is_sold && vehicle.expected_selling_price ? (
                            <>
                              Asking Price:{' '}
                              <span className="font-extrabold tabular-nums text-white">
                                {formatMoney(vehicle.expected_selling_price)}
                              </span>
                            </>
                          ) : undefined
                        }
                        className="!w-16 sm:!w-20"
                      />
                    )}
                  </div>
                </button>

                {!runningView && (
                  <div className="mt-2 flex items-center justify-between gap-1.5 border-t border-[#f0eae4] pt-2 dark:border-zinc-800">
                    <button type="button" onClick={() => props.onSelectVehicle(vehicle)} className="h-7 flex-1 rounded-lg border border-[#e2d8ce] px-2 text-[10px] font-bold text-gray-800 transition hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer">
                      Open
                    </button>
                    {props.companyAccountant && (
                      <button type="button" disabled={!props.canVehicleWrite} onClick={() => props.onMove(vehicle)} className="min-h-8 flex-1 whitespace-nowrap rounded-lg border border-[#e2d8ce] px-2 py-1 text-[10px] font-bold leading-tight text-gray-800 transition hover:bg-gray-50 disabled:opacity-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer">
                        Move Branch
                      </button>
                    )}
                  </div>
                )}
              </div>)}
            </div>
          ) : (
            <LockedTableShell
              footer={(props.hasPrevious || props.hasNext) ? <PageControls page={props.page} hasPrevious={props.hasPrevious} hasNext={props.hasNext} onChange={props.onPage} /> : undefined}
            >
              <table className="w-full border-collapse text-left text-xs">
                <thead className={LOCKED_TABLE_THEAD_CLASS}>
                  <tr>
                    <th className="px-3.5 py-2">Vehicle</th>
                    <th className="px-3.5 py-2">Branch</th>
                    <th className="px-3.5 py-2">Status</th>
                    <th className="px-3.5 py-2">Sale</th>
                    {!runningView && <th className="px-3.5 py-2 text-right">Actions</th>}
                  </tr>
                </thead>
                <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                  {props.vehicles.map((vehicle) => (
                    <tr key={vehicle.id} className="hover:bg-[var(--theme-primary-subtle)]">
                      <td className="px-3.5 py-2">
                        <button type="button" onClick={() => props.onSelectVehicle(vehicle)} className="flex items-center gap-2.5 text-left cursor-pointer">
                          <VehicleImageSlot
                            imageUrl={vehicle.image_url}
                            alt={`${vehicle.registration} ${vehicle.model}`}
                            size="thumbnail"
                            interactive={false}
                            enableLightbox
                            className="!h-9 !w-12 !rounded-md"
                          />
                          <div className="min-w-0">
                            <div className="truncate font-extrabold text-gray-950 dark:text-white">{vehicle.registration}</div>
                            <div className="truncate text-[11px] font-medium text-gray-600 dark:text-gray-300">{vehicle.model}</div>
                          </div>
                        </button>
                      </td>
                      <td className="whitespace-nowrap px-3.5 py-2 text-[11px] text-gray-600 dark:text-gray-300">{vehicle.branch_name}</td>
                      <td className="whitespace-nowrap px-3.5 py-2">
                        <div className="flex items-center gap-1">
                          <span className={`rounded-full px-2 py-0.5 text-[9px] font-bold ${vehicle.is_sold ? (vehicle.sale_payment_status === 'PAID' ? 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300' : 'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300') : 'border border-[#e2d8ce] bg-[#faf7f4] text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200'}`}>
                            {vehicle.is_sold ? (vehicle.sale_payment_status === 'PAID' ? 'Sold' : 'Advanced') : 'Active Stock'}
                          </span>
                          <span className={`rounded-full px-2 py-0.5 text-[9px] font-semibold ${vehicle.is_active ? 'bg-gray-100 text-gray-700 dark:bg-zinc-800 dark:text-gray-300' : 'bg-red-50 text-red-700 dark:bg-red-950/30 dark:text-red-300'}`}>
                            {vehicle.is_active ? 'Active' : 'Inactive'}
                          </span>
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-3.5 py-2 text-[11px] text-gray-500">
                        <div className="flex items-center gap-1.5">
                          <span>{vehicle.sale_id ? 'Sale linked' : 'No sale'}</span>
                          {vehicle.is_sold && <SalePaymentBadge status={vehicle.sale_payment_status} />}
                          {vehicle.is_sold && <HandoverStatusBadge isHandedOver={vehicle.is_handed_over} />}
                        </div>
                      </td>
                      {!runningView && (
                        <td className="whitespace-nowrap px-3.5 py-2 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button type="button" onClick={() => props.onSelectVehicle(vehicle)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold text-gray-800 transition hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer">
                              Open
                            </button>
                            {props.companyAccountant && (
                              <button type="button" disabled={!props.canVehicleWrite} onClick={() => props.onMove(vehicle)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold text-gray-800 transition hover:bg-gray-50 disabled:opacity-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer">
                                Move Branch
                              </button>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </LockedTableShell>
          )
        ) : <Empty>No backend vehicle records match this view.</Empty>}
        {viewMode === 'cards' && <PageControls page={props.page} hasPrevious={props.hasPrevious} hasNext={props.hasNext} onChange={props.onPage} />}
      </div>

      {props.selectedVehicle && (
        <div
          className="fixed inset-0 z-40 max-sm:z-[45] flex items-start justify-center overflow-y-auto bg-black/45 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
          onClick={() => props.onSelectVehicle(props.selectedVehicle!)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Vehicle workspace"
            className="my-auto flex max-h-[94vh] max-sm:max-h-[94dvh] w-full max-w-4xl flex-col overflow-hidden rounded-lg border border-[#e5ddd4] bg-white shadow-2xl dark:border-zinc-700 dark:bg-zinc-900"
            onClick={(event) => event.stopPropagation()}
          >
            {/* Sticky Clear Header */}
            <div className="shrink-0 border-b border-[#efe7df] bg-white px-4 py-2 dark:border-zinc-800 dark:bg-zinc-900 sm:px-5">
              <div className="flex items-start justify-between gap-3 max-sm:flex-wrap">
                <div className="flex min-w-0 items-center gap-3 max-sm:w-full">
                  <VehicleImageSlot
                    imageUrl={props.selectedVehicle.image_url}
                    alt={`${props.selectedVehicle.registration} ${props.selectedVehicle.model}`}
                    size="thumbnail"
                    interactive={false}
                    enableLightbox
                  />
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[10px] font-extrabold uppercase tracking-widest text-[var(--theme-primary)]">Vehicle workspace</span>
                      <span className={`rounded-full px-2 py-0.5 text-[9px] font-extrabold uppercase ${props.selectedVehicle.is_sold ? 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300' : 'border border-[#e2d8ce] bg-[#fcfaf8] text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200'}`}>
                        {props.selectedVehicle.is_sold ? 'Sold' : 'Active'}
                      </span>
                      {!props.selectedVehicle.is_sold && props.selectedVehicle.expected_selling_price && (
                        <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[10px] font-extrabold text-indigo-800 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-200">
                          Asking {formatMoney(props.selectedVehicle.expected_selling_price)}
                        </span>
                      )}
                      {(() => {
                        const investorName = props.financialPosition?.investor_responsibility?.investor_name ?? null;
                        const customerName = props.sale?.buyer_name || null;
                        return (
                          <>
                            {investorName && (
                              <span className="rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-[10px] font-extrabold text-sky-800 dark:border-sky-800 dark:bg-sky-950/50 dark:text-sky-200">
                                Investor: {investorName}
                              </span>
                            )}
                            {customerName ? (
                              <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[10px] font-extrabold text-amber-800 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
                                Customer: {customerName}
                              </span>
                            ) : !investorName && props.purchase?.seller_name ? (
                              <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[10px] font-extrabold text-amber-800 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
                                Company Stock · {props.purchase.seller_name}
                              </span>
                            ) : null}
                          </>
                        );
                      })()}
                    </div>
                    <h2 className="mt-0.5 truncate max-sm:whitespace-normal max-sm:overflow-visible max-sm:break-words text-sm font-extrabold text-gray-950 dark:text-white">{props.selectedVehicle.model} · {props.selectedVehicle.registration} <span className="text-xs font-medium text-gray-500">· {props.selectedVehicle.branch_name}</span></h2>
                    {(props.selectedVehicle.created_at || props.selectedVehicle.updated_at) && (
                      <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-gray-500 dark:text-gray-400">
                        {props.selectedVehicle.created_at && <span>Added {displayDateTime(props.selectedVehicle.created_at)}</span>}
                        {props.selectedVehicle.updated_at && props.selectedVehicle.updated_at !== props.selectedVehicle.created_at && (
                          <span>· Edited {displayDateTime(props.selectedVehicle.updated_at)}</span>
                        )}
                      </div>
                    )}
                  </div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0 max-sm:w-full max-sm:flex-wrap">
                  <button
                    type="button"
                    onClick={() => setVehiclePrintOpen(true)}
                    className="inline-flex h-7 items-center gap-1 rounded-md bg-[#18181b] px-2.5 text-[10px] font-bold text-white cursor-pointer"
                  >
                    <ReceiptText className="h-3 w-3" />
                    {props.sale ? 'Sale Bill' : 'Estimate Bill'}
                  </button>
                  {props.canVehicleWrite && (
                    <button
                      type="button"
                      onClick={() => props.onEditVehicle(props.selectedVehicle!)}
                      className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                    >
                      Edit Vehicle
                    </button>
                  )}
                  {props.companyAccountant && props.canVehicleWrite && (
                    <button
                      type="button"
                      onClick={() => props.onMove(props.selectedVehicle!)}
                      className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                    >
                      Move Branch
                    </button>
                  )}
                  {props.canVehicleWrite && !props.selectedVehicle.is_sold && props.companyAccountant && props.canInvestmentWrite && props.purchase && (
                    <button
                      type="button"
                      onClick={() => props.onReassignInvestor(props.selectedVehicle!)}
                      className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                    >
                      Reassign Investor
                    </button>
                  )}
                  {props.canVehicleWrite && !props.selectedVehicle.is_sold && !props.purchase && (
                    <button
                      type="button"
                      onClick={() => props.onDeactivateVehicle(props.selectedVehicle!)}
                      className="h-7 rounded-md border border-rose-200 px-2.5 text-[10px] font-bold text-rose-700 hover:bg-rose-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/30 cursor-pointer"
                    >
                      Deactivate Vehicle
                    </button>
                  )}
                  <button type="button" onClick={() => props.onSelectVehicle(props.selectedVehicle!)} aria-label="Close vehicle details" className="shrink-0 max-sm:min-h-11 max-sm:min-w-11 max-sm:ml-auto max-sm:flex max-sm:items-center max-sm:justify-center rounded-full border border-[#e2d8ce] p-1.5 text-gray-600 hover:bg-gray-100 dark:border-zinc-700 dark:text-gray-300 dark:hover:bg-zinc-800 cursor-pointer"><X className="h-4 w-4" /></button>
                </div>
              </div>
              {(props.canConfirmResult && props.financialPosition?.sale_id) && (
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  <button
                    ref={capRecoveryBtnRef}
                    type="button"
                    data-highlighted-action={props.highlightAction === 'capital_recovery' ? 'true' : undefined}
                    disabled={Boolean(props.financialPosition.capital_recovery?.is_complete) || moneyCents(props.financialPosition.actual_net_collection) <= 0n}
                    title={props.financialPosition.capital_recovery?.is_complete ? 'Capital recovery is already complete' : moneyCents(props.financialPosition.actual_net_collection) <= 0n ? 'Record Buyer receipts before confirming capital recovery' : undefined}
                    onClick={() => {
                      if (props.highlightAction === 'capital_recovery') props.onClearHighlightAction?.();
                      props.onCapitalRecovery();
                    }}
                    className={
                      props.highlightAction === 'capital_recovery'
                        ? 'inline-flex h-7 items-center gap-1.5 rounded-lg border-2 border-red-600 bg-red-600 px-3 text-[10px] font-extrabold text-white shadow-lg shadow-red-500/30 ring-4 ring-red-400/75 hover:bg-red-700 disabled:opacity-50 cursor-pointer'
                        : 'h-7 rounded-lg border border-[#e2d8ce] px-2.5 text-[10px] font-bold hover:bg-gray-50 disabled:opacity-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer'
                    }
                  >
                    {props.highlightAction === 'capital_recovery' && (
                      <span className="h-1.5 w-1.5 rounded-full bg-white animate-ping motion-reduce:animate-none" aria-hidden="true" />
                    )}
                    <span>Confirm capital recovery</span>
                  </button>
                  {props.companyAccountant && props.canVehicleWrite && props.canAccountingWrite &&
                    moneyCents(props.financialPosition.investor_fund_cost) > 0n &&
                    moneyCents(props.financialPosition.capital_recovery?.investor_principal ?? '0.00') > 0n &&
                    moneyCents(props.financialPosition.running_capital_cost) > 0n && moneyCents(props.financialPosition.buyer_refund_payable ?? '0.00') > 0n &&
                    <button
                      ref={refundReviewBtnRef}
                      type="button"
                      data-highlighted-action={props.highlightAction === 'refund_review' ? 'true' : undefined}
                      onClick={() => {
                        if (props.highlightAction === 'refund_review') props.onClearHighlightAction?.();
                        props.onPrincipalRefundReview();
                      }}
                      className={
                        props.highlightAction === 'refund_review'
                          ? 'inline-flex h-7 items-center gap-1.5 rounded-lg border-2 border-red-600 bg-red-600 px-3 text-[10px] font-extrabold text-white shadow-lg shadow-red-500/30 ring-4 ring-red-400/75 hover:bg-red-700 cursor-pointer'
                          : 'h-7 rounded-lg border border-[#e2d8ce] px-2.5 text-[10px] font-bold hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer'
                      }
                    >
                      {props.highlightAction === 'refund_review' && (
                        <span className="h-1.5 w-1.5 rounded-full bg-white animate-ping motion-reduce:animate-none" aria-hidden="true" />
                      )}
                      <span>Confirm principal refund obligation</span>
                    </button>}
                </div>
              )}
              {props.highlightAction && (
                <div role="alert" className="mt-2 flex items-center justify-between gap-2 rounded-lg border-2 border-red-400 bg-red-50 px-3 py-1.5 text-[11px] font-bold text-red-900 dark:border-red-700 dark:bg-red-950/45 dark:text-red-100">
                  <span>
                    {props.highlightAction === 'capital_recovery'
                      ? 'Action needed: Click "Confirm capital recovery" highlighted in red above.'
                      : props.highlightAction === 'refund_review'
                        ? 'Action needed: Click "Confirm principal refund obligation" highlighted in red above.'
                        : 'Action needed: Review and click "Confirm result" highlighted in red below.'}
                  </span>
                  <button
                    type="button"
                    aria-label="Dismiss action highlight"
                    onClick={() => props.onClearHighlightAction?.()}
                    className="shrink-0 rounded p-0.5 text-red-700 hover:bg-red-100 dark:text-red-200 dark:hover:bg-red-900/50 cursor-pointer"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>

            {/* Scrollable Body */}
            <div className="flex-1 space-y-2 overflow-y-auto p-2.5 sm:p-3">
            {props.onViewWorkers && <button type="button" onClick={() => props.onViewWorkers?.(props.selectedVehicle!)} className="min-h-10 rounded-lg border border-[#e2d8ce] px-3 text-xs font-bold dark:border-zinc-700">Vehicle workers</button>}
            {props.detailLoading ? <div role="status" className="py-5 text-center text-xs text-gray-500">Loading purchase and expense records…</div> : (
              <>
                {props.financialPosition && <VehicleFinancialPositionCard position={props.financialPosition} canConfirm={props.canConfirmResult} isConfirming={props.confirmingResult} confirmError={props.resultConfirmationError} onConfirm={props.onConfirmResult} canPayInvestorProfit={props.canPayInvestorProfit} onPayInvestorProfit={props.onPayInvestorProfit} investorOverdraftAmount={props.investorOverdraftAmount} onApplyProfitToOverdraft={props.onApplyProfitToOverdraft} canCreateInvestorLossOffset={props.canCreateInvestorLossOffset} lossOffsetOptions={props.lossOffsetOptions} lossOffsetOptionsLoading={props.lossOffsetOptionsLoading} lossOffsetOptionsError={props.lossOffsetOptionsError} creatingInvestorLossOffset={props.creatingInvestorLossOffset} investorLossOffsetError={props.investorLossOffsetError} onCreateInvestorLossOffset={props.onCreateInvestorLossOffset} canEndResponsibility={props.canEndResponsibility} endingResponsibility={props.endingResponsibility} endResponsibilityError={props.endResponsibilityError} onEndResponsibility={props.onEndResponsibility} highlightResultConfirm={props.highlightAction === 'result_confirmation'} onClearHighlight={props.onClearHighlightAction} onPaySellerDue={props.purchase ? () => { if (moneyCents(props.purchase!.seller_payable) > 0n) props.onPurchasePayment(props.purchase!); else props.onPurchaseCorrection(props.purchase!); } : undefined} />}
                {props.purchase ? (() => {
                  const purchasePaid = moneyCents(props.purchase.seller_payable) <= 0n;
                  return (
                    <div className="rounded-lg border border-[#e5ddd4] bg-white p-2 dark:border-zinc-800 dark:bg-zinc-900">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-bold uppercase text-gray-400">
                            <span>Purchase · {props.purchase.seller_name}{props.purchase.no_advance_warning ? ' · No advance paid' : ''}</span>
                            <span className={`rounded-full px-2 py-0.5 text-[9px] font-extrabold ${purchasePaid ? 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-[#18181b] text-white dark:bg-white dark:text-black'}`}>
                              {purchasePaid ? 'Paid' : 'Unpaid'}
                            </span>
                          </div>
                          <div className="mt-1 text-xs font-extrabold tabular-nums">
                            Cost {formatMoney(props.purchase.purchase_cost)}{' '}
                            <span className="font-medium text-gray-500">
                              {purchasePaid
                                ? `· Paid ${formatMoney(props.purchase.seller_paid)} · Payable ${formatMoney(props.purchase.seller_payable)}`
                                : `· Payable ${formatMoney(props.purchase.seller_payable)} · Paid ${formatMoney(props.purchase.seller_paid)}`}
                            </span>
                          </div>
                          <div className="mt-1 text-[10px] text-gray-500">
                            Investor Fund {formatMoney(props.purchase.investor_fund_amount)} · Running Capital {formatMoney(props.purchase.running_capital_amount)}
                            {(() => {
                              const unfunded = moneyCents(props.purchase.purchase_cost) - moneyCents(props.purchase.investor_fund_amount) - moneyCents(props.purchase.running_capital_amount);
                              return unfunded > 0n ? <span className="font-bold text-amber-700 dark:text-amber-300"> · Unfunded Due {formatMoney(moneyFromCents(unfunded))}</span> : null;
                            })()}
                          </div>
                          <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-gray-500 dark:text-gray-400">
                            <span>Purchase date {displayDateTime(props.purchase.purchased_at)}</span>
                            {props.purchase.correction_version > 0 && props.purchase.corrected_at && (
                              <span>· Edited {displayDateTime(props.purchase.corrected_at)}</span>
                            )}
                          </div>
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {!purchasePaid && (
                            <button
                              type="button"
                              disabled={!props.canAccountingWrite}
                              onClick={() => props.onPurchasePayment(props.purchase!)}
                              className="h-7 rounded-md bg-[#18181b] px-2.5 text-[10px] font-bold text-white hover:bg-black disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                            >
                              Pay
                            </button>
                          )}
                          <button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite || moneyCents(props.purchase.seller_paid) <= 0n} onClick={() => props.onPurchaseRefund(props.purchase!)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Refund</button>
                          {props.onPrintSellerReceipt && (
                            <button type="button" onClick={props.onPrintSellerReceipt} className="inline-flex h-7 items-center gap-1 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold dark:border-zinc-700 cursor-pointer"><ReceiptText className="h-3 w-3" />Purchase Bill</button>
                          )}
                          <button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite || (Boolean(props.purchase.investor_id) && !props.canInvestmentWrite)} onClick={() => props.onPurchaseCorrection(props.purchase!)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Edit Purchase & Funding</button>
                          {!props.selectedVehicle.is_sold && !props.expenses.some((exp) => !exp.is_reversed && !exp.stock_returned) && (
                            <button
                              type="button"
                              disabled={!props.canVehicleWrite || !props.canAccountingWrite || (Boolean(props.purchase.investor_id) && !props.canInvestmentWrite)}
                              onClick={() => props.onPurchaseReverse(props.purchase!)}
                              className="h-7 rounded-md border border-rose-200 px-2.5 text-[10px] font-bold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/30 cursor-pointer"
                            >
                              Reverse Purchase
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })() : !props.selectedVehicle.is_sold && <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#e5ddd4] bg-white px-3 py-2 dark:border-zinc-800 dark:bg-zinc-900"><div className="text-xs font-bold">No purchase record yet.</div><button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite} onClick={() => props.onPurchase(props.selectedVehicle!)} className="h-7 rounded-md bg-[#18181b] px-3 text-[10px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer">Record Purchase</button></div>}

                <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5"><h3 className="text-xs font-extrabold text-gray-900 dark:text-white">Direct vehicle expenses</h3><button type="button" disabled={!props.canVehicleWrite} onClick={() => props.onAddExpense(props.selectedVehicle!)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer"><Plus className="mr-1 inline h-3 w-3" />Add expense</button></div>
                {props.expenses.length ? (
                  <div className="overflow-x-auto rounded-lg border border-[#e5ddd4] bg-white dark:border-zinc-800 dark:bg-zinc-900">
                    <table className="w-full border-collapse text-left text-[11px]">
                      <thead className={LOCKED_TABLE_THEAD_CLASS}>
                        <tr>
                          <th className="w-7 px-2 py-1.5 text-center">#</th>
                          <th className="px-2 py-1.5 whitespace-nowrap">Date</th>
                          <th className="px-2 py-1.5">Item</th>
                          <th className="px-2 py-1.5 whitespace-nowrap">Funding</th>
                          <th className="px-2 py-1.5 text-right whitespace-nowrap">Amount</th>
                          <th className="px-2 py-1.5 text-center whitespace-nowrap">Status</th>
                          <th className="px-2 py-1.5 text-right whitespace-nowrap">Actions</th>
                        </tr>
                      </thead>
                      <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                        {props.expenses.map((expense, expenseIdx) => {
                          const stockReturned = Boolean(expense.stock_returned);
                          const isReversed = Boolean(expense.is_reversed);
                          const inactive = stockReturned || isReversed;
                          const isPaid = moneyCents(expense.payable) <= 0n;
                          const jobCompleted = expense.garage_job_status === 'COMPLETED';
                          const requiresInvestment = Boolean(expense.investor_id);
                          const cannotRefund = moneyCents(expense.paid_total) <= 0n;
                          const hasRefundsOrInventory = Boolean(expense.inventory_product_id) || (moneyCents(expense.applied_refund_total ?? '0.00') > 0n && moneyCents(expense.net_paid) > 0n);
                          const invAmtCents = moneyCents(expense.investor_fund_amount);
                          const runAmtCents = moneyCents(expense.running_capital_amount);
                          return (
                            <tr key={expense.id} className={`hover:bg-[var(--theme-primary-subtle)] ${isReversed ? 'opacity-60' : ''}`}>
                              <td className="px-2 py-1 text-center text-[10px] font-bold tabular-nums text-gray-400">
                                {expenseIdx + 1}
                              </td>
                              <td className="whitespace-nowrap px-2 py-1 text-[10px] tabular-nums text-gray-500 dark:text-gray-400">
                                {displayDateTime(expense.effective_at)}
                              </td>
                              <td className="px-2 py-1">
                                <div className="flex flex-wrap items-center gap-1">
                                  <span className={`font-bold ${isReversed ? 'line-through text-gray-500 dark:text-gray-400' : 'text-gray-950 dark:text-white'}`}>
                                    {expense.description || expense.category_name || expense.inventory_product_name || 'Vehicle expense'}
                                  </span>
                                  {expense.category_name && (
                                    <span className="rounded bg-sky-50 px-1.5 py-0.5 text-[9px] font-extrabold uppercase text-sky-700 dark:bg-sky-950/40 dark:text-sky-300">
                                      {expense.category_name}
                                    </span>
                                  )}
                                  {expense.garage_job_id && (
                                    props.onOpenGarageJobs ? (
                                      <button
                                        type="button"
                                        onClick={props.onOpenGarageJobs}
                                        title="Open Garage Jobs workspace"
                                        className="rounded bg-orange-50 px-1.5 py-0.5 text-[9px] font-extrabold uppercase text-orange-700 hover:bg-orange-100 dark:bg-orange-950/40 dark:text-orange-300 cursor-pointer"
                                      >
                                        Garage Job{jobCompleted ? ' · Completed' : ''}
                                      </button>
                                    ) : (
                                      <span className="rounded bg-orange-50 px-1.5 py-0.5 text-[9px] font-extrabold uppercase text-orange-700 dark:bg-orange-950/40 dark:text-orange-300">
                                        Garage Job{jobCompleted ? ' · Completed' : ''}
                                      </span>
                                    )
                                  )}
                                  {expense.is_post_settlement && (
                                    <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[9px] font-extrabold uppercase text-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300">
                                      Post-Settlement
                                    </span>
                                  )}
                                  {expense.supplier_name && (
                                    <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[9px] font-extrabold uppercase text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                                      Credit: {expense.supplier_name}
                                      {Number(expense.supplier_return_total ?? 0) > 0 ? ` (Ret ${formatMoney(expense.supplier_return_total)})` : ''}
                                    </span>
                                  )}
                                  {stockReturned && (
                                    <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[9px] font-extrabold uppercase text-gray-600 dark:bg-zinc-800 dark:text-gray-300">
                                      Stock Returned
                                    </span>
                                  )}
                                  {isReversed && (
                                    <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[9px] font-extrabold uppercase text-rose-700 dark:bg-rose-950/40 dark:text-rose-300">
                                      Reversed
                                    </span>
                                  )}
                                  {formatInventoryRowSummary(expense) && (
                                    <span className="text-[10px] font-semibold text-[var(--theme-primary)]">
                                      · {formatInventoryRowSummary(expense)}
                                    </span>
                                  )}
                                  {expense.corrected_at && (
                                    <span className="text-[9px] text-gray-400">· Edited</span>
                                  )}
                                </div>
                              </td>
                              <td className="whitespace-nowrap px-2 py-1 text-[10px] tabular-nums text-gray-500 dark:text-gray-400">
                                {invAmtCents > 0n && runAmtCents > 0n
                                  ? `Inv ${formatMoney(expense.investor_fund_amount)} · Run ${formatMoney(expense.running_capital_amount)}`
                                  : invAmtCents > 0n
                                    ? `Inv ${formatMoney(expense.investor_fund_amount)}`
                                    : `Run ${formatMoney(expense.running_capital_amount)}`}
                              </td>
                              <td className="whitespace-nowrap px-2 py-1 text-right font-extrabold tabular-nums text-gray-950 dark:text-white">
                                <span className={isReversed ? 'line-through text-gray-400' : ''}>
                                  {formatMoney(isReversed ? (expense.original_amount ?? expense.amount) : expense.amount)}
                                </span>
                                {!isPaid && !inactive && moneyCents(expense.paid_total) > 0n && (
                                  <span className="ml-1 text-[9px] font-bold text-amber-600 dark:text-amber-400">
                                    (Due {formatMoney(expense.payable)})
                                  </span>
                                )}
                              </td>
                              <td className="whitespace-nowrap px-2 py-1 text-center">
                                <span className={`inline-block rounded-full px-1.5 py-0.5 text-[9px] font-extrabold uppercase ${isReversed ? 'border border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300' : isPaid ? 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-[#18181b] text-white dark:bg-white dark:text-black'}`}>
                                  {isReversed ? 'Reversed' : stockReturned ? 'Returned' : isPaid ? 'Paid' : 'Unpaid'}
                                </span>
                              </td>
                              <td className="whitespace-nowrap px-2 py-1 text-right">
                                <div className="inline-flex flex-nowrap items-center justify-end gap-1">
                                  {!isPaid && !inactive && (
                                    <button
                                      type="button"
                                      disabled={!props.canAccountingWrite}
                                      title={jobCompleted ? 'Pay installment on expense linked to a completed Garage Job' : undefined}
                                      onClick={() => props.onExpensePayment(expense)}
                                      className="h-6 rounded bg-[#18181b] px-1.5 text-[10px] font-bold text-white hover:bg-black disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                                    >
                                      Pay
                                    </button>
                                  )}
                                  <button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite || (requiresInvestment && !props.canInvestmentWrite && Boolean(expense.inventory_product_id)) || inactive || cannotRefund} title={cannotRefund ? 'Expense has no cash payments to refund' : undefined} onClick={() => props.onExpenseRefund(expense)} className="h-6 rounded border border-[#e2d8ce] px-1.5 text-[10px] font-bold disabled:opacity-40 dark:border-zinc-700 cursor-pointer">Refund</button>
                                  <button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite || (requiresInvestment && !props.canInvestmentWrite) || inactive} title={jobCompleted ? 'Post-completion override confirmation required in form' : undefined} onClick={() => props.onExpenseCorrection(expense)} className="h-6 rounded border border-[#e2d8ce] px-1.5 text-[10px] font-bold disabled:opacity-40 dark:border-zinc-700 cursor-pointer">Edit</button>
                                  {!inactive && !expense.inventory_product_id && expense.supplier_id && Number(expense.supplier_net_credit ?? 0) > 0 && (
                                    <button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite} onClick={() => props.onExpenseSupplierReturn(expense)} className="h-6 rounded border border-sky-200 bg-sky-50 px-1.5 text-[10px] font-bold text-sky-700 hover:bg-sky-100 disabled:opacity-40 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300 cursor-pointer">Return</button>
                                  )}
                                  <button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite || (requiresInvestment && !props.canInvestmentWrite) || inactive || hasRefundsOrInventory} title={hasRefundsOrInventory ? 'Reverse via Inventory Return or settle non-zero net paid refunds first' : jobCompleted ? 'Post-completion override confirmation required in form' : undefined} onClick={() => props.onExpenseReverse(expense)} className="h-6 rounded border border-rose-200 px-1.5 text-[10px] font-bold text-rose-700 hover:bg-rose-50 disabled:opacity-40 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/30 cursor-pointer">Delete</button>
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                      <tfoot className="border-t border-[#e5ddd4] bg-[#faf8f6] text-[11px] font-extrabold text-gray-900 dark:border-zinc-800 dark:bg-zinc-950/60 dark:text-white">
                        <tr>
                          <td colSpan={4} className="px-2 py-1.5 text-right text-[10px] uppercase tracking-wide text-gray-500">
                            Total ({props.expenses.filter((e) => !e.is_reversed && !e.stock_returned).length} active)
                          </td>
                          <td className="whitespace-nowrap px-2 py-1.5 text-right tabular-nums">
                            {formatMoney(moneyFromCents(props.expenses.reduce((sum, e) => (e.is_reversed || e.stock_returned ? sum : sum + moneyCents(e.amount)), 0n)))}
                          </td>
                          <td colSpan={2} />
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                ) : <div className="rounded-lg border border-[#e5ddd4] bg-white px-3 py-2.5 text-center text-xs font-medium text-gray-500 dark:border-zinc-800 dark:bg-zinc-900 dark:text-gray-400">No direct vehicle expenses recorded.</div>}
                <PageControls page={props.detailPage} hasPrevious={props.detailHasPrevious} hasNext={props.detailHasNext} onChange={props.onDetailPage} />

                {props.routeKey === 'Running Capital' && !props.detailLoading && props.expenseRunningCapitalTotal !== undefined && <div className="rounded-lg border border-dashed border-[#e2d8ce] p-2.5 text-[11px] text-gray-600 dark:border-zinc-700 dark:text-gray-300"><strong>Vehicle Company Running Capital:</strong> {formatMoney(moneyFromCents(moneyCents(props.purchase?.running_capital_amount ?? '0.00') + moneyCents(props.expenseRunningCapitalTotal)))}. This includes expenses visible under the selected Branch filter.</div>}

                {props.sale && <div className="rounded-lg border border-[#e5ddd4] bg-white p-2.5 dark:border-zinc-800 dark:bg-zinc-900"><div className="flex flex-wrap items-center justify-between gap-2"><div><div className="flex flex-wrap items-center gap-1.5 text-[10px] font-bold uppercase text-gray-400"><span>{salePaymentStatusForSale(props.sale) === 'PAID' ? 'Confirmed Sale' : 'Advanced Sale'} · {props.sale.buyer_name}</span><SalePaymentBadge status={salePaymentStatusForSale(props.sale)} /><HandoverStatusBadge isHandedOver={props.sale.is_handed_over} handoverAt={props.sale.handover_at} /></div><div className="mt-1 text-xs font-extrabold">Sale {formatMoney(props.sale.sale_price)} · <span className="text-emerald-700 dark:text-emerald-400">Received {formatMoney(props.sale.net_received)}</span> · <span className={moneyCents(props.sale.receivable) > 0n ? 'text-red-600 dark:text-red-400' : 'text-gray-500'}>Receivable {formatMoney(props.sale.receivable)}</span></div><div className="mt-1 text-[10px] text-gray-500">Buyer refund payable {formatMoney(props.sale.refund_payable)} · Buyer {props.sale.buyer_phone}</div><div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-gray-500 dark:text-gray-400"><span>Sold {displayDateTime(props.sale.sold_at)}</span>{props.sale.handover_at && <span>· Handover {displayDateTime(props.sale.handover_at)}</span>}{props.sale.corrections.length > 0 && <span>· Edited {displayDateTime(props.sale.corrections[props.sale.corrections.length - 1].recorded_at)}</span>}</div></div><div className="flex flex-wrap gap-1.5"><button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite || (Boolean(props.sale.investor_funded) && !props.canInvestmentWrite) || moneyCents(props.sale.receivable) <= 0n} onClick={() => props.onSaleReceipt(props.sale!)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Receipt</button><button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite || moneyCents(props.sale.refund_payable) <= 0n} onClick={() => props.onSaleRefund(props.sale!)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Refund</button><button type="button" disabled={!props.canVehicleWrite || !props.canAccountingWrite} onClick={() => props.onSaleCorrection(props.sale!)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Correct Sale</button>{props.sale.is_handed_over === false && <button type="button" disabled={!props.canVehicleWrite} onClick={() => props.onSaleHandover(props.sale!)} className="h-7 rounded-md bg-emerald-600 px-2.5 text-[10px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer">Mark Handed Over</button>}<button type="button" disabled={!props.canVehicleWrite || (moneyCents(props.sale.net_received) > 0n && !props.canAccountingWrite) || (Boolean(props.sale.investor_funded) && !props.canInvestmentWrite)} title="Reverse Sale and return vehicle to Unsold (including open post-confirmation deals)" onClick={() => props.onSaleReverse(props.sale!)} className="h-7 rounded-md border border-rose-200 px-2.5 text-[10px] font-bold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/30 cursor-pointer">Return to Unsold</button></div></div><SaleCorrectionHistory corrections={props.sale.corrections} /></div>}
                {props.reversedSales && props.reversedSales.length > 0 && (
                  <details className="rounded-lg border border-rose-200/70 bg-rose-50/40 px-2.5 py-2 dark:border-rose-900/50 dark:bg-rose-950/20">
                    <summary className="cursor-pointer text-[11px] font-bold text-rose-800 dark:text-rose-200">
                      Prior Reversed Sales ({props.reversedSales.length})
                    </summary>
                    <ul className="mt-2 space-y-1.5 text-[11px] text-gray-700 dark:text-gray-300">
                      {props.reversedSales.map((revSale) => (
                        <li key={revSale.id} className="rounded-md border border-rose-200/60 bg-white/80 px-2.5 py-1.5 dark:border-rose-900/40 dark:bg-zinc-900/70">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="line-through font-bold">{revSale.buyer_name} · {formatMoney(revSale.sale_price)}</span>
                            <span className="rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[9px] font-extrabold uppercase text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">Reversed</span>
                          </div>
                          {revSale.reversal && (
                            <p className="mt-0.5 text-[10px] text-gray-500">
                              Sold {displayDate(revSale.sold_at)} · Reversed {displayDate(revSale.reversal.effective_at)} · {revSale.reversal.reason}
                            </p>
                          )}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
                {!props.selectedVehicle.is_sold && props.purchase && !runningView && <button type="button" disabled={!props.canVehicleWrite} onClick={() => props.onSale(props.selectedVehicle!)} className="h-8 rounded-md bg-[#18181b] px-3.5 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer">Confirm Sale</button>}
              </>
            )}
            </div>
          </div>
        </div>
      )}
      {!props.canVehicleWrite && <Notice>Vehicle Management is OFF. Existing backend records are read-only, except permitted pre-existing payables when Accounting is ON.</Notice>}
      {vehiclePrintOpen && props.selectedVehicle && currentCompany && user && (
        <React.Suspense fallback={null}>
          <StockSaleBillModal
            companyId={currentCompany.id}
            companyName={props.companyName}
            userId={user.id}
            vehicle={props.selectedVehicle}
            purchase={props.purchase}
            financialPosition={props.financialPosition}
            expenses={props.expenses}
            sale={props.sale}
            canVehicleWrite={props.canVehicleWrite}
            canAccountingWrite={props.canAccountingWrite}
            formatDate={displayDate}
            onConfirmSale={
              !props.selectedVehicle.is_sold && props.purchase && !runningView
                ? () => props.onSale(props.selectedVehicle!)
                : undefined
            }
            onClose={() => setVehiclePrintOpen(false)}
          />
        </React.Suspense>
      )}
    </>
  );
}

function SalesPanel(props: {
  routeKey: RouteKey; sales: Phase5Sale[]; includeReversed: boolean; onToggleIncludeReversed: (next: boolean) => void; branches: Array<BranchSummary | BranchListItem>; branchId: string; onBranch: (value: string) => void;
  investors: Phase5Investor[]; investorId: string; onInvestor: (value: string) => void; search: string; onSearch: (value: string) => void;
  onReceipt: (sale: Phase5Sale) => void; onRefund: (sale: Phase5Sale) => void; onCorrection: (sale: Phase5Sale) => void; onHandover: (sale: Phase5Sale) => void; onReverse: (sale: Phase5Sale) => void; onOpenWorkspace?: (sale: Phase5Sale) => void;
  page: number; hasPrevious: boolean; hasNext: boolean; onPage: (page: number) => void; canRead: boolean; canVehicleWrite: boolean; canAccountingWrite: boolean; canInvestmentWrite: boolean;
}) {
  const [viewMode, setViewMode] = useState<EntityViewMode>('rows');
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-1 flex-wrap items-center gap-2">
          <label className="relative min-w-[190px] flex-1 sm:max-w-xs"><span className="sr-only">Search sales</span><input value={props.search} onChange={(event) => props.onSearch(event.target.value)} placeholder="Search reg, model, buyer..." className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white" /></label>
          <BranchFilter branches={props.branches} value={props.branchId} onChange={props.onBranch} />
          <InvestorFilter investors={props.investors} value={props.investorId} onChange={props.onInvestor} />
          <label className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-[11px] font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-200 cursor-pointer">
            <input
              type="checkbox"
              checked={props.includeReversed}
              onChange={(event) => props.onToggleIncludeReversed(event.target.checked)}
              className="h-3.5 w-3.5 accent-[var(--theme-primary)]"
            />
            <span>Show Reversed Sales</span>
          </label>
        </div>
        <EntityViewToggle value={viewMode} onChange={setViewMode} />
      </div>
      <div>
        {props.sales.length ? (
          viewMode === 'rows' ? (
            <LockedTableShell
              footer={(props.hasPrevious || props.hasNext) ? <PageControls page={props.page} hasPrevious={props.hasPrevious} hasNext={props.hasNext} onChange={props.onPage} /> : undefined}
            >
              <table className="w-full border-collapse text-left text-xs">
                <thead className={LOCKED_TABLE_THEAD_CLASS}>
                  <tr>
                    <th className="px-3.5 py-2">Vehicle / Buyer</th>
                    <th className="px-3.5 py-2">Branch / Date</th>
                    <th className="px-3.5 py-2 text-right">Sale</th>
                    <th className="px-3.5 py-2 text-right">Received</th>
                    <th className="px-3.5 py-2 text-right">Due</th>
                    <th className="px-3.5 py-2 text-right">Refund Payable</th>
                    <th className="px-3.5 py-2 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                  {props.sales.map((sale) => {
                    const isRev = Boolean(sale.is_reversed);
                    return (
                    <tr key={sale.id} className={`hover:bg-[var(--theme-primary-subtle)] ${isRev ? 'opacity-65' : ''}`}>
                      <td className="px-3.5 py-2.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className={`font-extrabold text-gray-950 dark:text-white ${isRev ? 'line-through text-gray-500 dark:text-gray-400' : ''}`}>{sale.vehicle_registration} · {sale.vehicle_model}</span>
                          {isRev ? (
                            <span className="rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[9px] font-bold uppercase text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
                              Reversed
                            </span>
                          ) : (
                            <span className={`rounded-full px-2 py-0.5 text-[9px] font-bold ${salePaymentStatusForSale(sale) === 'PAID' ? 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300' : 'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300'}`}>
                              {salePaymentStatusForSale(sale) === 'PAID' ? 'Sold' : 'Advanced'}
                            </span>
                          )}
                          <SalePaymentBadge status={salePaymentStatusForSale(sale)} />
                          <HandoverStatusBadge isHandedOver={sale.is_handed_over} handoverAt={sale.handover_at} />
                          {sale.investor_funded && (
                            <span className="rounded-full border border-[#e2d8ce] bg-[#faf7f4] px-2 py-0.5 text-[9px] font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300">
                              Investor Funded
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 text-[10px] text-gray-500">{sale.buyer_name} · {sale.buyer_phone}</div>
                        {isRev && sale.reversal && (
                          <div className="mt-0.5 text-[10px] font-medium text-rose-700 dark:text-rose-300">
                            Reversed {displayDate(sale.reversal.effective_at)} · {sale.reversal.reason}
                          </div>
                        )}
                        <SaleCorrectionHistory corrections={sale.corrections} />
                      </td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-[11px] text-gray-600 dark:text-gray-300">
                        <div>{sale.branch_name}</div>
                        <div className="text-[10px] text-gray-400">{displayDate(sale.sold_at)}</div>
                      </td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-right font-bold tabular-nums">{formatMoney(sale.sale_price)}</td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-right font-bold tabular-nums">{formatMoney(sale.net_received)}</td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-right font-extrabold tabular-nums text-[var(--theme-primary)]">{formatMoney(sale.receivable)}</td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-right font-bold tabular-nums">{formatMoney(sale.refund_payable)}</td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-right">
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          <button type="button" disabled={isRev || !props.canVehicleWrite || !props.canAccountingWrite || (Boolean(sale.investor_funded) && !props.canInvestmentWrite) || moneyCents(sale.receivable) <= 0n} onClick={() => props.onReceipt(sale)} className="h-7 rounded-md bg-[#18181b] px-2.5 text-[10px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer">Add Receipt</button>
                          <button type="button" disabled={isRev || !props.canVehicleWrite || !props.canAccountingWrite || moneyCents(sale.refund_payable) <= 0n} onClick={() => props.onRefund(sale)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Buyer Refund</button>
                          <button type="button" disabled={isRev || !props.canVehicleWrite || !props.canAccountingWrite} onClick={() => props.onCorrection(sale)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Correct Sale</button>
                          {!isRev && sale.is_handed_over === false && (
                            <button type="button" disabled={!props.canVehicleWrite} onClick={() => props.onHandover(sale)} className="h-7 rounded-md bg-emerald-600 px-2.5 text-[10px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer">Mark Handed Over</button>
                          )}
                          {props.onOpenWorkspace && (
                            <button type="button" onClick={() => props.onOpenWorkspace?.(sale)} className="h-7 rounded-md border border-[#e2d8ce] px-2.5 text-[10px] font-bold hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer">Workspace</button>
                          )}
                          <button
                            type="button"
                            disabled={isRev || !props.canVehicleWrite || (moneyCents(sale.net_received) > 0n && !props.canAccountingWrite) || (Boolean(sale.investor_funded) && !props.canInvestmentWrite)}
                            title={isRev ? 'Sale is already reversed' : 'Reverse Sale and return vehicle to Unsold'}
                            onClick={() => props.onReverse(sale)}
                            className="h-7 rounded-md border border-rose-200 px-2.5 text-[10px] font-bold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/30 cursor-pointer"
                          >Return to Unsold</button>
                        </div>
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </LockedTableShell>
          ) : (
            <div className={ENTITY_CARD_GRID_CLASS}>
              {props.sales.map((sale) => {
                const isRev = Boolean(sale.is_reversed);
                return (
                <div key={sale.id} className={`group flex h-full flex-col justify-between rounded-lg border border-[#e5ddd4] bg-white p-2.5 shadow-2xs transition hover:border-[#dfd4c8] hover:shadow-md dark:border-zinc-800 dark:bg-zinc-950/60 dark:hover:border-zinc-700 ${isRev ? 'opacity-65' : ''}`}>
                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-1 pb-1.5">
                      <span className="rounded-full border border-[#e5ddd4] bg-[#faf7f4] px-2 py-0.5 text-[9px] font-bold text-gray-800 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-100">
                        {isRev ? 'Reversed' : salePaymentStatusForSale(sale) === 'PAID' ? 'Sold' : 'Advanced'}
                      </span>
                      {!isRev && (
                        <div className="flex flex-wrap items-center gap-1">
                          <SalePaymentBadge status={salePaymentStatusForSale(sale)} />
                          {sale.is_handed_over === false && <HandoverStatusBadge isHandedOver={false} />}
                        </div>
                      )}
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className={`truncate text-xs font-extrabold tracking-tight text-gray-950 dark:text-white ${isRev ? 'line-through text-gray-500' : ''}`}>{sale.vehicle_registration}</div>
                        <div className="mt-0.5 truncate text-[11px] font-semibold text-gray-700 dark:text-gray-300">{sale.vehicle_model}</div>
                        <div className="mt-0.5 truncate text-[10px] text-gray-500 dark:text-gray-400">
                          {sale.branch_name} · {sale.buyer_name} · {displayDate(sale.sold_at)}
                        </div>
                      </div>
                      {sale.vehicle_image_url && (
                        <VehicleImageSlot
                          imageUrl={sale.vehicle_image_url}
                          alt={`${sale.vehicle_registration} ${sale.vehicle_model}`}
                          size="thumbnail"
                          className="!w-16 sm:!w-20"
                        />
                      )}
                    </div>
                    <div className="mt-1.5 grid grid-cols-2 gap-1.5 border-t border-[#f0eae4] pt-1.5 px-0.5 text-[11px] tabular-nums dark:border-zinc-800">
                      <div className="flex items-baseline justify-between gap-1">
                        <span className="text-[9px] text-gray-400">Sale</span>
                        <span className="font-extrabold text-gray-950 dark:text-white">{formatMoney(sale.sale_price)}</span>
                      </div>
                      <div className="flex items-baseline justify-between gap-1">
                        <span className="text-[9px] text-gray-400">Due</span>
                        <span className="font-extrabold text-[var(--theme-primary)]">{formatMoney(sale.receivable)}</span>
                      </div>
                    </div>
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-1.5 border-t border-[#f0eae4] pt-1.5 dark:border-zinc-800">
                    <button type="button" disabled={isRev || !props.canVehicleWrite || !props.canAccountingWrite || (Boolean(sale.investor_funded) && !props.canInvestmentWrite) || moneyCents(sale.receivable) <= 0n} onClick={() => props.onReceipt(sale)} className="h-7 flex-1 rounded-lg bg-[#18181b] px-2 text-[10px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer">Add Receipt</button>
                    <button type="button" disabled={isRev || !props.canVehicleWrite || !props.canAccountingWrite || moneyCents(sale.refund_payable) <= 0n} onClick={() => props.onRefund(sale)} className="h-7 flex-1 rounded-lg border border-[#e2d8ce] px-2 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Buyer Refund</button>
                    <button type="button" disabled={isRev || !props.canVehicleWrite || !props.canAccountingWrite} onClick={() => props.onCorrection(sale)} className="h-7 flex-1 rounded-lg border border-[#e2d8ce] px-2 text-[10px] font-bold disabled:opacity-50 dark:border-zinc-700 cursor-pointer">Correct Price</button>
                    {!isRev && sale.is_handed_over === false && (
                      <button type="button" disabled={!props.canVehicleWrite} onClick={() => props.onHandover(sale)} className="h-7 flex-1 rounded-lg bg-emerald-600 px-2 text-[10px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer">Mark Handed Over</button>
                    )}
                    {props.onOpenWorkspace && (
                      <button type="button" onClick={() => props.onOpenWorkspace?.(sale)} className="h-7 flex-1 rounded-lg border border-[#e2d8ce] px-2 text-[10px] font-bold hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer">Workspace</button>
                    )}
                    <button
                      type="button"
                      disabled={isRev || !props.canVehicleWrite || (moneyCents(sale.net_received) > 0n && !props.canAccountingWrite) || (Boolean(sale.investor_funded) && !props.canInvestmentWrite) || Boolean(sale.has_confirmed_result)}
                      title={isRev ? 'Sale is already reversed' : sale.has_confirmed_result ? 'Cannot return to Unsold after Vehicle Profit/Loss result is confirmed' : 'Reverse Sale and return vehicle to Unsold'}
                      onClick={() => props.onReverse(sale)}
                      className="h-7 flex-1 rounded-lg border border-rose-200 px-2 text-[10px] font-bold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/30 cursor-pointer"
                    >Return to Unsold</button>
                  </div>
                </div>
                );
              })}
            </div>
          )
        ) : <Empty>No confirmed Sale records are available in this view.</Empty>}
        {viewMode === 'cards' && <PageControls page={props.page} hasPrevious={props.hasPrevious} hasNext={props.hasNext} onChange={props.onPage} />}
      </div>
      {!props.canVehicleWrite && <Notice>Vehicle Management is OFF. New sales, receipts, refunds and corrections are disabled according to the current module gates.</Notice>}
      {!props.canAccountingWrite && <Notice>Accounting is OFF. Actual receipts and refunds cannot be posted.</Notice>}
      {props.canVehicleWrite && props.canAccountingWrite && !props.canInvestmentWrite && props.sales.some((sale) => Boolean(sale.investor_funded)) && <Notice>Investment is OFF. Receipts for Investor-funded Vehicles are paused; Sale corrections and buyer refunds remain available. Phase 5 does not refresh Investor Profit calculations or post Investor settlements; have an Accountant review affected records manually.</Notice>}
    </>
  );
}

function SaleCorrectionHistory({ corrections }: { corrections: Phase5SaleCorrection[] }) {
  if (!corrections.length) return null;
  return (
    <details className="mt-2 rounded-lg border border-[#eee6de] bg-gray-50 px-2.5 py-2 dark:border-zinc-800 dark:bg-zinc-950">
      <summary className="cursor-pointer text-[10px] font-bold text-gray-600 dark:text-gray-300">Price correction history ({corrections.length})</summary>
      <ol className="mt-2 flex flex-col gap-2">
        {corrections.map((correction) => (
          <li key={correction.id} className="border-t border-[#eee6de] pt-2 first:border-0 first:pt-0 dark:border-zinc-800">
            <div className="text-[10px] font-bold">v{correction.version} · {formatMoney(correction.previous_sale_price)} → {formatMoney(correction.sale_price)}</div>
            <p className="mt-0.5 text-[10px] text-gray-700 dark:text-gray-300">{correction.reason}</p>
            <p className="mt-0.5 text-[9px] text-gray-500">Effective {displayDateTime(correction.effective_at)} · Recorded {displayDateTime(correction.recorded_at)}</p>
          </li>
        ))}
      </ol>
    </details>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="rounded-lg border border-[#e5ddd4] bg-white px-3 py-5 text-center text-xs font-medium text-gray-500 dark:border-zinc-800 dark:bg-zinc-900 dark:text-gray-400">{children}</div>;
}

function ShareAgreementModal({
  companyId,
  userId,
  investor,
  onClose,
}: {
  companyId: string;
  userId: string;
  investor: Phase5Investor;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [sharePercentage, setSharePercentage] = useState('');
  const [effectiveAt, setEffectiveAt] = useState(localDateTime);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const agreementsQuery = useQuery({
    queryKey: ['companies', userId, companyId, ...PHASE5_ROOT, 'profit-share-agreements', investor.id] as const,
    queryFn: ({ signal }) => phase5Api.profitShareAgreements(companyId, investor.id, signal),
    retry: false,
  });

  const createMutation = useMutation({
    mutationFn: () => {
      const formattedPct = parseSharePercentage4dp(sharePercentage);
      if (!formattedPct) {
        throw new Error('Share percentage must be between 0 and 100 with up to 4 decimal places.');
      }
      return phase5Api.createProfitShareAgreement(companyId, userId, investor.id, {
        share_percentage: formattedPct,
        effective_at: toIso(effectiveAt),
      });
    },
    onSuccess: async () => {
      setSharePercentage('');
      setErrorMessage(null);
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: ['companies', userId, companyId, ...PHASE5_ROOT, 'profit-share-agreements', investor.id],
        }),
        queryClient.invalidateQueries({
          queryKey: ['companies', userId, companyId, ...PHASE5_ROOT, 'vehicle-financial-position'],
        }),
      ]);
    },
    onError: (err: unknown) => {
      setErrorMessage(errorText(err));
    },
  });

  const rows = [...(agreementsQuery.data ?? [])].reverse();

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !createMutation.isPending) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Share Agreement for ${investor.name}`}
        className="w-full max-w-lg rounded-2xl border border-[#eee6de] bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
      >
        <div className="mb-4 flex items-start justify-between gap-2 border-b border-[#f0e7df] pb-3 dark:border-zinc-800">
          <div>
            <h3 className="text-sm font-extrabold text-gray-950 dark:text-white">
              Share Agreement · {investor.name}
            </h3>
            <p className="mt-0.5 text-[11px] text-gray-500">
              Applies to vehicles purchased at or after the effective time. Existing locked vehicle snapshots are never altered.
            </p>
          </div>
          <button
            type="button"
            aria-label="Close Share Agreement modal"
            disabled={createMutation.isPending}
            onClick={onClose}
            className="rounded-full p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form
          onSubmit={(event) => {
            event.preventDefault();
            setErrorMessage(null);
            createMutation.mutate();
          }}
          className="space-y-3"
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="agreement-share-pct" className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                Investor Share (%) *
              </label>
              <input
                id="agreement-share-pct"
                type="number"
                min="0"
                max="100"
                step="0.0001"
                required
                placeholder="e.g. 50.0000"
                value={sharePercentage}
                onChange={(event) => setSharePercentage(event.target.value)}
                className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              />
            </div>
            <div>
              <label htmlFor="agreement-effective-at" className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                Effective Date & Time *
              </label>
              <input
                id="agreement-effective-at"
                type="datetime-local"
                required
                value={effectiveAt}
                onChange={(event) => setEffectiveAt(event.target.value)}
                className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              />
            </div>
          </div>

          {errorMessage && <Notice tone="error">{errorMessage}</Notice>}

          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={createMutation.isPending}
              onClick={onClose}
              className="h-9 rounded-lg border border-[#e2d8ce] px-3.5 text-xs font-bold text-gray-700 dark:border-zinc-700 dark:text-gray-300 cursor-pointer"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={createMutation.isPending}
              className="h-9 rounded-lg bg-[#18181b] px-4 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
            >
              {createMutation.isPending ? 'Saving…' : 'Save Agreement'}
            </button>
          </div>
        </form>

        <div className="mt-4 border-t border-[#f0e7df] pt-3 dark:border-zinc-800">
          <h4 className="mb-2 text-xs font-bold text-gray-800 dark:text-gray-200">Saved Agreements</h4>
          {agreementsQuery.isLoading ? (
            <p className="text-xs text-gray-500">Loading agreements…</p>
          ) : agreementsQuery.isError ? (
            <p className="text-xs text-red-600">{errorText(agreementsQuery.error)}</p>
          ) : rows.length === 0 ? (
            <p className="text-xs text-gray-500">No share agreements configured yet.</p>
          ) : (
            <ul className="max-h-44 space-y-1.5 overflow-y-auto text-xs">
              {rows.map((row) => (
                <li
                  key={row.id}
                  className="flex items-center justify-between rounded-lg border border-[#eee6de] px-3 py-2 dark:border-zinc-800"
                >
                  <span className="font-extrabold text-gray-900 dark:text-white">
                    {Number(row.share_percentage)}% Investor Share
                  </span>
                  <span className="text-[11px] text-gray-500">
                    Effective {displayDateTime(row.effective_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
