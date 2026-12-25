import React, { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { accountingAccounts, accountingCategories } from '../../api/accountingApi';
import { garageApi, GarageCharge, GarageCustomerCost, GarageJob, GarageReceipt } from '../../api/garageApi';
import { queryKeys } from '../../api/queryKeys';
import type { GaragePrintDocument } from '../../utils/garagePrint';
import { GarageCustomerHistory } from './GarageCustomerHistory';
import { GarageCostPayments } from './GarageCostPayments';
import { GaragePrintModal } from './GaragePrintModal';
import { CustomerVehicleBillModal } from './CustomerVehicleBillModal';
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
import { DateTimeStepField } from './DateTimeStepField';

type Action = 'charge' | 'cost' | 'costCorrection' | 'receipt' | 'supplierReturn';
interface Props { companyId: string; userId: string; job: GarageJob; accountingEnabled: boolean; canWrite?: boolean; canSettleAccounting?: boolean; disabled?: boolean; onBusyChange?: (busy: boolean) => void }

export const GarageCustomerFinance: React.FC<Props> = ({ companyId, userId, job, accountingEnabled, canWrite = true, canSettleAccounting = canWrite, disabled = false, onBusyChange }) => {
  const client = useQueryClient();
  const [action, setAction] = useState<Action | null>(null);
  const [amount, setAmount] = useState('');
  const [discountAmount, setDiscountAmount] = useState('');
  const [discountReason, setDiscountReason] = useState('');
  const [description, setDescription] = useState('');
  const [costCategoryId, setCostCategoryId] = useState('');
  const [supplierId, setSupplierId] = useState('');
  const [returningCost, setReturningCost] = useState<GarageCustomerCost | null>(null);
  const [reference, setReference] = useState('');
  const [voucher, setVoucher] = useState('');
  const [accountId, setAccountId] = useState('');
  const [receiptDate, setReceiptDate] = useState('');
  const [invAttachment, setInvAttachment] = useState<InventoryAttachmentState>(
    EMPTY_INVENTORY_ATTACHMENT,
  );
  const [costPage, setCostPage] = useState(1);
  const [correctingCost, setCorrectingCost] = useState<GarageCustomerCost | null>(null);
  const [cancellingCost, setCancellingCost] = useState<GarageCustomerCost | null>(null);
  const [cancelReason, setCancelReason] = useState('');
  const [chargeVersion, setChargeVersion] = useState(0);
  const [paymentCostId, setPaymentCostId] = useState<string | null>(null);
  const [printMenuOpen, setPrintMenuOpen] = useState(false);
  const [printState, setPrintState] = useState<{ document: GaragePrintDocument; receiptId?: string | null } | null>(null);
  const [billModalOpen, setBillModalOpen] = useState(false);
  const [unpaidPrompt, setUnpaidPrompt] = useState(false);
  const printAfterReceipt = useRef(false);
  const formRef = useRef<HTMLFormElement>(null);
  const chargeChanged = action === 'charge' && chargeVersion !== (job.charge_version ?? 0);
  const [history, setHistory] = useState<{ kind: 'charges' | 'receipts' | 'cost'; costId?: string } | null>(null);
  const costs = useQuery({ queryKey: ['garage', userId, companyId, 'customer-costs', job.id, costPage], queryFn: ({ signal }) => garageApi.customerCosts(companyId, job.id, costPage, signal), retry: false });
  const accounts = useQuery({ queryKey: queryKeys.accountingAccounts(userId, companyId), queryFn: ({ signal }) => accountingAccounts(companyId, signal), enabled: action === 'receipt' && accountingEnabled, retry: false });
  const categoriesQuery = useQuery({ queryKey: queryKeys.accountingCategories(userId, companyId), queryFn: ({ signal }) => accountingCategories(companyId, signal), enabled: action === 'cost' && accountingEnabled, retry: false });
  const branchProducts = useInventoryProducts(
    userId,
    { companyId, branchId: job.branch_id, isActive: true, page: 1 },
    { enabled: action === 'cost' && Boolean(companyId && userId && job.branch_id) },
  );
  const selectedInvProduct =
    invAttachment.selectedProduct?.id === invAttachment.productId
      ? invAttachment.selectedProduct
      : (branchProducts.data?.results ?? []).find(
          (item) => item.id === invAttachment.productId,
        );
  const invCalc = computeInventoryTotal(
    selectedInvProduct,
    invAttachment.quantity,
    invAttachment.priceType,
    invAttachment.fittingCharge,
  );
  const isInventoryCost = action === 'cost' && Boolean(invAttachment.productId);
  useEffect(() => {
    if (job.status !== 'OPEN') {
      if (action === 'charge' || action === 'cost' || action === 'costCorrection') {
        setAction(null);
      }
      setCancellingCost(null);
    }
  }, [job.status, action]);
  const mutation = useMutation({ mutationFn: async (): Promise<GarageCharge | GarageCustomerCost | GarageReceipt> => {
    if (action === 'charge') {
      if (chargeChanged) throw new Error('The charge changed. Close and reopen the form to review it.');
      const correcting = (job.charge_version ?? 0) > 0;
      if (correcting && !description.trim()) throw new Error('Reason for correction is required.');
      if (!correcting && !voucher.trim()) throw new Error('Voucher / bill number is required.');
      const disc = discountAmount.trim() && Number(discountAmount) > 0 ? discountAmount.trim() : '';
      const discReason = discountReason.trim();
      return garageApi.charge(companyId, userId, job.id, correcting
        ? { amount, ...(disc ? { discount_amount: disc } : {}), ...(discReason ? { discount_reason: discReason } : {}), expected_version: chargeVersion, reason: description.trim() }
        : { amount, ...(disc ? { discount_amount: disc } : {}), ...(discReason ? { discount_reason: discReason } : {}), expected_version: chargeVersion, reason: description.trim(), reference: voucher.trim() });
    }
    if (action === 'cost') {
      if (!voucher.trim()) throw new Error('Voucher / bill number is required.');
      if (invAttachment.productId) {
        return garageApi.customerCost(companyId, userId, job.id, {
          description: description.trim(),
          ...(costCategoryId ? { category_id: costCategoryId } : {}),
          reference: voucher.trim(),
          inventory_product_id: invAttachment.productId,
          inventory_quantity: invAttachment.quantity,
          inventory_price_type: invAttachment.priceType,
          fitting_charge: invAttachment.fittingCharge || '0.00',
        });
      }
      const disc = discountAmount.trim() && Number(discountAmount) > 0 ? discountAmount.trim() : '';
      const discReason = discountReason.trim();
      return garageApi.customerCost(companyId, userId, job.id, {
        amount,
        ...(disc ? { discount_amount: disc } : {}),
        ...(discReason ? { discount_reason: discReason } : {}),
        description: description.trim(),
        ...(costCategoryId ? { category_id: costCategoryId } : {}),
        ...(supplierId ? { supplier_id: supplierId } : {}),
        reference: voucher.trim(),
      });
    }
    if (action === 'supplierReturn' && returningCost) {
      if (!description.trim() || description.trim().length < 3) {
        throw new Error('Return reason must be at least 3 characters.');
      }
      return garageApi.supplierReturnCustomerCost(companyId, userId, job.id, returningCost.id, {
        amount,
        reason: description.trim(),
        ...(reference.trim() ? { reference: reference.trim() } : {}),
      });
    }
    if (action === 'costCorrection' && correctingCost) {
      if (!description.trim()) throw new Error('Reason for correction is required.');
      const disc = discountAmount.trim() && Number(discountAmount) > 0 ? discountAmount.trim() : '';
      const discReason = discountReason.trim();
      return garageApi.correctCustomerCost(companyId, userId, job.id, correctingCost.id, {
        amount,
        ...(disc ? { discount_amount: disc } : {}),
        ...(discReason ? { discount_reason: discReason } : {}),
        expected_version: correctingCost.version,
        reason: description.trim(),
      });
    }
    if (action === 'receipt') {
      if (!reference.trim()) throw new Error('Receipt reference is required.');
      return garageApi.receipt(companyId, userId, job.id, { amount, account_id: accountId, reference: reference.trim(), ...(receiptDate ? { effective_at: new Date(receiptDate).toISOString() } : {}) });
    }
    throw new Error('Choose an action.');
  }, onMutate: () => onBusyChange?.(true), onSuccess: async (result) => {
    if (action === 'receipt') {
      await client.invalidateQueries({ queryKey: queryKeys.accountingBase(userId, companyId) });
      if (printAfterReceipt.current) {
        printAfterReceipt.current = false;
        setPrintState({ document: 'receipt', receiptId: (result as GarageReceipt).id });
      }
    }
    if (action === 'cost' && invAttachment.productId) {
      await client.invalidateQueries({ queryKey: queryKeys.inventory.base(userId, companyId) });
    }
    if (action === 'cost' || action === 'costCorrection' || action === 'supplierReturn') {
      await client.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
    }
    await Promise.all([
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'job', job.id] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'jobs'] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'customer-costs', job.id] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'charges', job.id] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'history', job.id] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'print', job.id] }),
    ]);
    setAction(null); setAmount(''); setDiscountAmount(''); setDiscountReason(''); setDescription(''); setCostCategoryId(''); setSupplierId(''); setReturningCost(null); setReference(''); setVoucher(''); setAccountId(''); setReceiptDate(''); setInvAttachment(EMPTY_INVENTORY_ATTACHMENT);
  }, onError: () => { printAfterReceipt.current = false; }, onSettled: () => onBusyChange?.(false) });
  const cancelCostMutation = useMutation({
    mutationFn: async () => {
      if (!cancellingCost) throw new Error('Select a cost to cancel.');
      if (!cancelReason.trim()) throw new Error('A cancellation reason is required.');
      return garageApi.cancelCustomerCost(companyId, userId, job.id, cancellingCost.id, { reason: cancelReason.trim() });
    },
    onMutate: () => onBusyChange?.(true),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'job', job.id] }),
        client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'jobs'] }),
        client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'customer-costs', job.id] }),
        client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'history', job.id] }),
        client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'print', job.id] }),
        client.invalidateQueries({ queryKey: queryKeys.inventory.base(userId, companyId) }),
        client.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] }),
      ]);
      setCancellingCost(null);
      setCancelReason('');
    },
    onSettled: () => onBusyChange?.(false),
  });
  const choose = (next: Action, cost?: GarageCustomerCost) => { mutation.reset(); cancelCostMutation.reset(); printAfterReceipt.current = false; setCancellingCost(null); setCancelReason(''); setAction(next); setChargeVersion(job.charge_version ?? 0); setCorrectingCost(cost ?? null); setReturningCost(next === 'supplierReturn' ? (cost ?? null) : null); setAmount(next === 'supplierReturn' ? (cost?.supplier_net_credit ?? cost?.amount ?? '') : (cost?.amount ?? '')); setDiscountAmount(next === 'charge' ? (job.customer_charge_discount ?? '') : (cost?.discount_amount ?? '')); setDiscountReason(next === 'charge' ? (job.customer_charge_discount_reason ?? '') : (cost?.discount_reason ?? '')); setDescription(''); setCostCategoryId(''); setSupplierId(next === 'costCorrection' ? (cost?.supplier_id ?? '') : ''); setReference(''); setVoucher(cost?.reference ?? ''); setAccountId(''); setReceiptDate(''); setInvAttachment(EMPTY_INVENTORY_ATTACHMENT); };
  const openPrint = (document: GaragePrintDocument, receiptId?: string | null) => {
    setPrintMenuOpen(false);
    if (document === 'charge' && job.customer_charge != null && Number(job.outstanding ?? '0') > 0) {
      setUnpaidPrompt(true);
      return;
    }
    setPrintState({ document, receiptId: receiptId ?? null });
  };
  const activeAccounts = accounts.data?.filter(account => account.is_active) ?? [];
  const needsVoucher = action === 'cost' || (action === 'charge' && (job.charge_version ?? 0) === 0);
  const anyPending = mutation.isPending || cancelCostMutation.isPending;
  return <div className="space-y-3 border-t border-gray-100 pt-3 dark:border-zinc-800">
    <h3 className="text-xs font-bold">Customer job amounts</h3>
    <p className="text-xs text-gray-500">Recorded cost ₹{job.customer_cost_total ?? '0.00'}</p>
    <p className="text-xs text-gray-500">Recorded costs do not automatically change the customer charge.</p>
    <div className="flex flex-wrap gap-2 text-xs">
      <button type="button" disabled={disabled || mutation.isPending} onClick={() => setBillModalOpen(true)} className="rounded bg-[#18181b] px-2.5 py-1 font-bold text-white disabled:opacity-40 dark:bg-white dark:text-black cursor-pointer">Bill</button>
      <button type="button" disabled={disabled || mutation.isPending} onClick={() => setHistory({ kind: 'charges' })} className="rounded border border-gray-300 px-2 py-1">Charge history</button>
      <button type="button" disabled={disabled || mutation.isPending} onClick={() => setHistory({ kind: 'receipts' })} className="rounded border border-gray-300 px-2 py-1">Receipt history</button>
      <div className="relative">
        <button type="button" aria-haspopup="menu" aria-expanded={printMenuOpen} disabled={disabled || mutation.isPending} onClick={() => setPrintMenuOpen(open => !open)} className="rounded border border-gray-300 px-2 py-1">Print ▾</button>
        {printMenuOpen && <div role="menu" aria-label="Print" className="absolute left-0 z-20 mt-1 w-64 space-y-1 rounded border border-gray-200 bg-white p-2 shadow-lg dark:border-zinc-700 dark:bg-zinc-900">
          <button type="button" role="menuitem" onClick={() => openPrint('charge')} className="block w-full rounded px-2 py-1 text-left hover:bg-gray-100 dark:hover:bg-zinc-800">Customer bill / charge</button>
          <button type="button" role="menuitem" onClick={() => openPrint('receipt')} className="block w-full rounded px-2 py-1 text-left hover:bg-gray-100 dark:hover:bg-zinc-800">Payment receipt</button>
          <button type="button" role="menuitem" onClick={() => openPrint('cost')} className="block w-full rounded px-2 py-1 text-left hover:bg-gray-100 dark:hover:bg-zinc-800">Job cost sheet (internal)</button>
        </div>}
      </div>
    </div>
    {costs.isPending && <p role="status" className="text-xs">Loading costs…</p>}{costs.isError && <p role="alert" className="text-xs text-red-600">Costs could not be loaded.</p>}
    {costs.isSuccess && <><ul className="space-y-2 text-xs">{costs.data.results.map(cost => {
      const invSummary = formatInventoryRowSummary(cost);
      const closedCost = Boolean(cost.is_cancelled || cost.stock_returned);
      const canCancelCost = canWrite && job.status === 'OPEN' && !closedCost && Number(cost.paid) === 0 && Number(cost.refunded) === 0;
      const canSupplierReturn = canWrite && job.status === 'OPEN' && !closedCost && !cost.inventory_product_id && Boolean(cost.supplier_id) && Number(cost.supplier_net_credit ?? 0) > 0;
      return <li key={cost.id} className="flex flex-wrap items-center justify-between gap-2"><div><span className={closedCost ? 'line-through text-gray-400' : ''}>{cost.description || cost.category_name || cost.inventory_product_name || 'Customer cost'} · ₹{closedCost && cost.original_amount ? cost.original_amount : cost.amount}{cost.reference ? ` · Voucher ${cost.reference}` : ''} · Paid ₹{cost.paid} · Due ₹{cost.payable}</span>{cost.category_name && <span className="ml-1.5 rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[9px] font-extrabold uppercase text-sky-700 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300">{cost.category_name}</span>}{cost.supplier_name && <span className="ml-1.5 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[9px] font-extrabold uppercase text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">Credit: {cost.supplier_name}{Number(cost.supplier_return_total ?? 0) > 0 ? ` (Ret ₹${cost.supplier_return_total})` : ''}</span>}{cost.is_cancelled && <span className="ml-1.5 rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-bold text-gray-600 dark:bg-zinc-800 dark:text-gray-300">Cancelled{cost.cancellation_reason ? ` (${cost.cancellation_reason})` : ''}</span>}{!cost.is_cancelled && cost.stock_returned && <span className="ml-1.5 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800 dark:bg-amber-950/50 dark:text-amber-300">Stock returned</span>}{invSummary && <div className="mt-0.5 text-[11px] font-medium text-[var(--theme-primary)]">{invSummary}</div>}</div><span className="flex flex-wrap gap-2"><button type="button" disabled={disabled || anyPending} onClick={() => setPrintState({ document: 'cost' })} className="rounded border border-gray-300 px-2 py-1">Print</button><button type="button" disabled={disabled || anyPending} onClick={() => setHistory({ kind: 'cost', costId: cost.id })} className="rounded border border-gray-300 px-2 py-1">History</button><button type="button" disabled={disabled || anyPending} onClick={() => { setPaymentCostId(cost.id); setAction(null); setCancellingCost(null); }} className="rounded border border-gray-300 px-2 py-1">Payments</button>{canWrite && job.status === 'OPEN' && !closedCost && <button type="button" disabled={disabled || anyPending} onClick={() => choose('costCorrection', cost)} className="rounded border border-gray-300 px-2 py-1">Correct</button>}{canSupplierReturn && <button type="button" disabled={disabled || anyPending} onClick={() => choose('supplierReturn', cost)} className="rounded border border-sky-300 px-2 py-1 text-sky-700 dark:border-sky-900 dark:text-sky-300">Return</button>}{canCancelCost && <button type="button" disabled={disabled || anyPending} onClick={() => { cancelCostMutation.reset(); setAction(null); setCancellingCost(cost); setCancelReason(''); }} className="rounded border border-red-300 px-2 py-1 text-red-700 dark:border-red-900 dark:text-red-300">Cancel cost</button>}</span></li>;
    })}</ul>{costs.data.results.length === 0 && <p className="text-xs text-gray-500">No customer job costs.</p>}<div className="flex gap-3 text-xs"><button type="button" disabled={disabled || !costs.data.previous} onClick={() => { setPaymentCostId(null); setCostPage(p => p - 1); }} className="disabled:opacity-40">Previous</button><span>Page {costPage}</span><button type="button" disabled={disabled || !costs.data.next} onClick={() => { setPaymentCostId(null); setCostPage(p => p + 1); }} className="disabled:opacity-40">Next</button></div></>}
    {cancellingCost && canWrite && job.status === 'OPEN' && (
      <form
        onSubmit={event => {
          event.preventDefault();
          if (!anyPending && cancelReason.trim()) cancelCostMutation.mutate();
        }}
        className="space-y-2 rounded border border-red-200 p-3 dark:border-red-900/60"
      >
        <h4 className="text-xs font-semibold">Cancel unpaid cost: {cancellingCost.description || cancellingCost.inventory_product_name || cancellingCost.reference}</h4>
        <fieldset disabled={anyPending} className="space-y-2">
          <label htmlFor="garage-cancel-cost-reason" className="block text-xs">Reason for cancellation</label>
          <input id="garage-cancel-cost-reason" required maxLength={500} value={cancelReason} onChange={event => setCancelReason(event.target.value)} className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900" />
          {cancelCostMutation.isError && <p role="alert" className="text-xs text-red-600">{cancelCostMutation.error instanceof Error ? cancelCostMutation.error.message : 'Cost could not be cancelled.'}</p>}
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={anyPending || !cancelReason.trim()} className="rounded bg-red-600 px-3 py-2 text-xs text-white disabled:opacity-40">{cancelCostMutation.isPending ? 'Cancelling…' : 'Confirm cancel'}</button>
            <button type="button" onClick={() => { setCancellingCost(null); setCancelReason(''); }} className="rounded border border-gray-300 px-3 py-2 text-xs">Back</button>
          </div>
        </fieldset>
      </form>
    )}
    {paymentCostId && costs.data?.results.find(cost => cost.id === paymentCostId) && (
      <div
        className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4 backdrop-blur-[1px]"
        role="presentation"
        onMouseDown={event => {
          if (event.target === event.currentTarget && !disabled && !anyPending) setPaymentCostId(null);
        }}
      >
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Cost payments dialog"
          className="w-full max-w-xl max-h-[88vh] overflow-y-auto rounded-2xl border border-gray-200 bg-white p-3 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
        >
          <GarageCostPayments
            key={paymentCostId}
            companyId={companyId}
            userId={userId}
            jobId={job.id}
            cost={costs.data.results.find(cost => cost.id === paymentCostId)!}
            canWrite={canWrite}
            canSettle={canSettleAccounting}
            accountingEnabled={accountingEnabled}
            disabled={disabled || anyPending}
            onBusyChange={onBusyChange ?? (() => {})}
            onClose={() => setPaymentCostId(null)}
          />
        </div>
      </div>
    )}
    {history && <GarageCustomerHistory key={`${history.kind}:${history.costId ?? ''}`} companyId={companyId} userId={userId} jobId={job.id} kind={history.kind} costId={history.costId} canCorrect={canSettleAccounting && accountingEnabled} disabled={disabled || anyPending} onBusyChange={onBusyChange} onPrint={(kind, id) => kind === 'receipts' ? openPrint('receipt', id) : openPrint('charge')} onClose={() => setHistory(null)} />}
    {(canWrite || canSettleAccounting) && <fieldset disabled={disabled} className="space-y-3"><div className="flex flex-wrap gap-2 text-xs">
      {canWrite && job.status === 'OPEN' && <><button type="button" disabled={anyPending} onClick={() => choose('charge')} className="rounded border border-gray-300 px-3 py-2">{job.customer_charge == null ? 'Set charge' : 'Correct charge'}</button><button type="button" disabled={anyPending} onClick={() => choose('cost')} className="rounded border border-gray-300 px-3 py-2">Add cost</button></>}
      {canSettleAccounting && accountingEnabled && job.customer_charge != null && <button type="button" disabled={anyPending || job.outstanding == null || Number(job.outstanding) <= 0} onClick={() => choose('receipt')} className="rounded border border-gray-300 px-3 py-2 disabled:opacity-40">Record receipt</button>}
    </div>
    {action && <form ref={formRef} onSubmit={event => { event.preventDefault(); if (!mutation.isPending && !chargeChanged) mutation.mutate(); }} className="space-y-2 rounded border border-gray-200 p-3 dark:border-zinc-800">
      <h4 className="text-xs font-semibold">{action === 'charge' ? 'Customer charge' : action === 'cost' ? 'Customer job cost' : action === 'costCorrection' ? `Correct ${correctingCost?.description ?? 'cost'}` : action === 'supplierReturn' ? `Supplier return — ${returningCost?.supplier_name ?? 'shop'}` : 'Customer receipt'}</h4>
      <fieldset disabled={mutation.isPending} className="space-y-2">
        {action === 'cost' && (
          <InventoryAttachmentSection
            companyId={companyId}
            userId={userId}
            branchId={job.branch_id}
            value={invAttachment}
            onChange={setInvAttachment}
            disabled={mutation.isPending}
            idPrefix="garage-cost-inv"
          />
        )}
        {!isInventoryCost && (
          <>
            <label htmlFor="garage-finance-amount" className="block text-xs">Amount</label>
            <input id="garage-finance-amount" type="number" min={action === 'charge' ? '0' : '0.01'} step="0.01" required value={amount} onChange={event => setAmount(event.target.value)} className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900" />
          </>
        )}
        {(action === 'charge' || action === 'cost' || action === 'costCorrection') && (
          <div className="grid gap-2 sm:grid-cols-2">
            <div>
              <label htmlFor="garage-finance-discount" className="block text-xs">Discount (₹, optional)</label>
              <input id="garage-finance-discount" type="number" min="0" step="0.01" placeholder="0.00" value={discountAmount} onChange={event => setDiscountAmount(event.target.value)} className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900" />
            </div>
            <div>
              <label htmlFor="garage-finance-discount-reason" className="block text-xs">Discount reason (optional)</label>
              <input id="garage-finance-discount-reason" maxLength={500} placeholder="Optional note" value={discountReason} onChange={event => setDiscountReason(event.target.value)} className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900" />
            </div>
          </div>
        )}
        {action === 'cost' && (
          <SmartCategorySelect
            companyId={companyId}
            userId={userId}
            kind="GARAGE_COST"
            label="Cost category (optional)"
            categories={categoriesQuery.data ?? []}
            canManage={canWrite && accountingEnabled}
            disabled={mutation.isPending}
            value={costCategoryId}
            onChange={(categoryId, categoryLabel) => {
              setCostCategoryId(categoryId);
              if (categoryLabel && !description) setDescription(categoryLabel);
            }}
            placeholder="Search or add cost category..."
          />
        )}
        {action === 'cost' && !isInventoryCost && (
          <SupplierSelectField
            userId={userId}
            companyId={companyId}
            branchId={job.branch_id}
            value={supplierId}
            onChange={setSupplierId}
            disabled={mutation.isPending}
          />
        )}
        {action !== 'receipt' && <><label htmlFor="garage-finance-description" className="block text-xs">{action === 'cost' ? 'Description (optional)' : action === 'charge' && (job.charge_version ?? 0) === 0 ? 'Note (optional)' : action === 'supplierReturn' ? 'Reason for return (min 3 chars)' : 'Reason for correction'}</label><input id="garage-finance-description" value={description} onChange={event => setDescription(event.target.value)} required={action === 'costCorrection' || action === 'supplierReturn' || (action === 'charge' && (job.charge_version ?? 0) > 0)} maxLength={500} className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900" />{action === 'cost' && <p className="text-xs text-gray-500">Records the cost; it does not record a payment.</p>}</>}
        {needsVoucher && <><label htmlFor="garage-finance-voucher" className="block text-xs">Voucher / bill number</label><input id="garage-finance-voucher" required maxLength={200} value={voucher} onChange={event => setVoucher(event.target.value)} className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900" /><p className="text-xs text-gray-500">Enter a unique bill / voucher number for this Company.</p></>}
        {action === 'receipt' && <><label htmlFor="garage-receipt-account" className="block text-xs">Cash / Bank account</label><select id="garage-receipt-account" value={accountId} onChange={event => setAccountId(event.target.value)} required className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900"><option value="">Select account</option>{activeAccounts.map(account => <option key={account.id} value={account.id}>{account.label} · {account.account_type}</option>)}</select>{accounts.isPending && <p role="status" className="text-xs">Loading accounts…</p>}{accounts.isError && <p role="alert" className="text-xs text-red-600">Accounts could not be loaded.</p>}<label htmlFor="garage-receipt-reference" className="block text-xs">Receipt reference</label><input id="garage-receipt-reference" required maxLength={200} value={reference} onChange={event => setReference(event.target.value)} className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900" /><label htmlFor="garage-receipt-date" className="block text-xs">Received date and time (optional)</label><DateTimeStepField id="garage-receipt-date" value={receiptDate} disabled={mutation.isPending} onChange={setReceiptDate} /><p className="text-xs text-gray-500">Leave blank to use the current time. Only record money actually received. Outstanding ₹{job.outstanding ?? '—'}.</p></>}
        {chargeChanged && <p role="alert" className="text-xs text-red-600">The charge changed. Cancel and reopen the form to review the latest amount.</p>}
        {mutation.isError && <p role="alert" className="text-xs text-red-600">{mutation.error instanceof Error ? mutation.error.message : 'Could not save.'}</p>}
        <div className="flex flex-wrap gap-2"><button type="submit" onClick={() => { printAfterReceipt.current = false; }} disabled={chargeChanged || mutation.isPending || (action === 'receipt' && (!accounts.isSuccess || !accountId)) || (isInventoryCost && Boolean(invCalc.stockError))} className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">{mutation.isPending ? 'Saving…' : 'Save'}</button>{action === 'receipt' && <button type="button" disabled={chargeChanged || mutation.isPending || !accounts.isSuccess || !accountId} onClick={() => { printAfterReceipt.current = true; formRef.current?.requestSubmit(); }} className="rounded border border-gray-300 px-3 py-2 text-xs disabled:opacity-40">{mutation.isPending ? 'Saving…' : 'Save & print'}</button>}<button type="button" onClick={() => { printAfterReceipt.current = false; setAction(null); }} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button></div>
      </fieldset>
    </form>}</fieldset>}
    {unpaidPrompt && <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-3" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) setUnpaidPrompt(false); }}>
      <section role="dialog" aria-modal="true" aria-label="Bill is not fully paid" className="w-full max-w-md space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900">
        <h4 className="text-sm font-bold">Bill is not fully paid</h4>
        <p className="text-xs text-gray-600 dark:text-gray-300">Outstanding ₹{job.outstanding ?? '—'}. Record the money received now, or print the bill as unpaid.</p>
        {canSettleAccounting && accountingEnabled && <button type="button" onClick={() => { setUnpaidPrompt(false); choose('receipt'); printAfterReceipt.current = true; }} className="block w-full rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white">Record receipt & print</button>}
        <button type="button" onClick={() => { setUnpaidPrompt(false); setPrintState({ document: 'charge' }); }} className="block w-full rounded border border-gray-300 px-3 py-2 text-xs">Print bill only (unpaid)</button>
        <button type="button" onClick={() => setUnpaidPrompt(false)} className="block w-full rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button>
      </section>
    </div>}
    {printState && <GaragePrintModal companyId={companyId} userId={userId} jobId={job.id} document={printState.document} receiptId={printState.receiptId ?? null} canCompleteOnPrint={canWrite} onClose={() => setPrintState(null)} />}
    {billModalOpen && <CustomerVehicleBillModal companyId={companyId} userId={userId} jobId={job.id} canWrite={canWrite} defaultCopy="customer" onClose={() => setBillModalOpen(false)} />}
  </div>;
};
