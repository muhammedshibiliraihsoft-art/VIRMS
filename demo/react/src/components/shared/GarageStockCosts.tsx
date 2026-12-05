import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { garageApi, GarageJob, GarageStockCost } from '../../api/garageApi';
import { useInventoryProducts } from '../../api/inventoryQueries';
import { phase5Api } from '../../api/phase5Api';
import { queryKeys } from '../../api/queryKeys';
import {
  computeInventoryTotal,
  EMPTY_INVENTORY_ATTACHMENT,
  InventoryAttachmentSection,
  InventoryAttachmentState,
} from './InventoryAttachmentSection';

interface Props { companyId: string; userId: string; job: GarageJob; canWrite: boolean; canChooseInvestor: boolean; onBusyChange: (busy: boolean) => void }

export const GarageStockCosts: React.FC<Props> = ({ companyId, userId, job, canWrite, canChooseInvestor, onBusyChange }) => {
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const [form, setForm] = useState<'create' | 'link' | null>(null);
  const [expensePage, setExpensePage] = useState(1);
  const [investorPage, setInvestorPage] = useState(1);
  const [amount, setAmount] = useState('');
  const [description, setDescription] = useState('');
  const [expenseId, setExpenseId] = useState('');
  const [investorId, setInvestorId] = useState('');
  const [inventory, setInventory] = useState<InventoryAttachmentState>(EMPTY_INVENTORY_ATTACHMENT);

  const costs = useQuery({ queryKey: ['garage', userId, companyId, 'stock-costs', job.id, page], queryFn: ({ signal }) => garageApi.stockCosts(companyId, job.id, page, signal), retry: false });
  const financialPosition = useQuery({
    queryKey: ['garage', userId, companyId, 'vehicle-financial-position', job.vehicle_id],
    queryFn: ({ signal }) => phase5Api.vehicleFinancialPosition?.(companyId, job.vehicle_id, signal) ?? Promise.resolve(null),
    enabled: Boolean(phase5Api.vehicleFinancialPosition) && (form === 'create' || canWrite),
    retry: false,
  });
  const expenses = useQuery({ queryKey: ['garage', userId, companyId, 'available-expenses', job.vehicle_id, job.branch_id, expensePage], queryFn: ({ signal }) => phase5Api.expenses(companyId, job.vehicle_id, { branchId: job.branch_id, page: expensePage }, signal), enabled: form === 'link', retry: false });
  const investors = useQuery({ queryKey: ['garage', userId, companyId, 'investors', investorPage], queryFn: ({ signal }) => phase5Api.investors(companyId, investorPage, signal), enabled: form === 'create' && canChooseInvestor, retry: false });
  const branchProducts = useInventoryProducts(
    userId,
    { companyId, branchId: job.branch_id, isActive: true, page: 1 },
    { enabled: Boolean(form === 'create' && companyId && userId && job.branch_id) },
  );
  const selectedInvProduct =
    (inventory.selectedProduct?.id === inventory.productId ? inventory.selectedProduct : undefined) ??
    (branchProducts.data?.results ?? []).find((item) => item.id === inventory.productId);
  const invCalc = computeInventoryTotal(selectedInvProduct, inventory.quantity, inventory.priceType, inventory.fittingCharge);
  const isInventoryCost = Boolean(inventory.productId);

  useEffect(() => {
    if (job.status !== 'OPEN') {
      setForm(null);
    }
  }, [job.status]);

  const activeResp = financialPosition.data?.investor_responsibility;
  const lockedInvestorId = activeResp
    ? (activeResp.status === 'ACTIVE' ? activeResp.investor_id : null)
    : (financialPosition.data?.investor_id ?? job.vehicle_investor_id ?? null);
  const lockedInvestorName = activeResp?.status === 'ACTIVE'
    ? activeResp.investor_name
    : (job.vehicle_investor_name ?? investors.data?.results.find((inv) => inv.id === lockedInvestorId)?.name ?? null);
  const effectiveInvestorId = lockedInvestorId ?? investorId;
  const branchRestrictedInvestorCost = Boolean(lockedInvestorId && !canChooseInvestor);

  const mutation = useMutation({
    mutationFn: async (): Promise<GarageStockCost> => {
      if (form === 'create') {
        if (branchRestrictedInvestorCost) {
          throw new Error('This Vehicle is Investor-funded. A Company-level Accountant is required to add new costs.');
        }
        return garageApi.createStockCost(companyId, userId, job.id, isInventoryCost ? {
          amount: null,
          description: description.trim(),
          investor_id: effectiveInvestorId || null,
          inventory_product_id: inventory.productId,
          inventory_quantity: inventory.quantity,
          inventory_price_type: inventory.priceType,
          fitting_charge: inventory.fittingCharge || '0.00',
        } : {
          amount,
          description: description.trim(),
          investor_id: effectiveInvestorId || null,
        });
      }
      if (form === 'link') return garageApi.linkStockCost(companyId, userId, job.id, expenseId);
      throw new Error('Choose a cost action.');
    },
    onMutate: () => onBusyChange(true),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'stock-costs', job.id] }),
        client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'available-expenses', job.vehicle_id] }),
        client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'vehicle-financial-position', job.vehicle_id] }),
        client.invalidateQueries({ queryKey: ['companies', userId, companyId, 'phase5'] }),
        client.invalidateQueries({ queryKey: queryKeys.inventory.base(userId, companyId) }),
      ]);
      setForm(null); setAmount(''); setDescription(''); setExpenseId(''); setInvestorId(''); setInventory(EMPTY_INVENTORY_ATTACHMENT);
    },
    onSettled: () => onBusyChange(false),
  });
  const inputClass = 'w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900';
  const choose = (next: 'create' | 'link') => {
    mutation.reset();
    setForm(next);
    setAmount('');
    setDescription('');
    setExpenseId('');
    setInvestorId('');
    setInventory(EMPTY_INVENTORY_ATTACHMENT);
  };
  return <section aria-label="Stock job costs" className="space-y-2 border-t border-gray-100 pt-3 dark:border-zinc-800"><h3 className="text-xs font-bold">Stock job costs</h3><p className="text-xs text-gray-500">Costs are linked to the Vehicle Expense record. No payment is made here.</p>
    {costs.isPending && <p role="status" className="text-xs">Loading costs…</p>}{costs.isError && <p role="alert" className="text-xs text-red-600">Costs could not be loaded.</p>}
    {costs.isSuccess && <>
      <ul className="space-y-1.5 text-xs">
        {costs.data.results.map(cost => {
          const isPaid = cost.payable !== undefined && Number(cost.payable) <= 0;
          return <li key={cost.id} className="rounded border border-gray-100 px-2.5 py-1.5 dark:border-zinc-800">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">{cost.description || cost.inventory_product_name || 'Stock cost'} · ₹{cost.amount}</span>
              {cost.payable !== undefined && (
                <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${isPaid ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-200'}`}>
                  {isPaid ? 'Paid' : `Payable ₹${cost.payable}`}
                </span>
              )}
            </div>
            {(cost.paid_amount !== undefined || cost.investor_name || cost.inventory_product_name) && (
              <div className="mt-0.5 flex flex-wrap gap-2 text-[11px] text-gray-500">
                {cost.paid_amount !== undefined && <span>Paid ₹{cost.paid_amount}{cost.refunded_amount && Number(cost.refunded_amount) > 0 ? ` · Refunded ₹${cost.refunded_amount}` : ''}</span>}
                {cost.investor_name && <span>Investor: {cost.investor_name} (Fund ₹{cost.investor_fund_amount ?? '0.00'} · Running ₹{cost.running_capital_amount ?? '0.00'})</span>}
                {cost.inventory_product_name && <span>Stock: {cost.inventory_product_name} × {cost.inventory_quantity ?? '1'} {cost.inventory_product_unit ?? ''}</span>}
              </div>
            )}
          </li>;
        })}
      </ul>
      {costs.data.results.length === 0 && <p className="text-xs text-gray-500">No linked costs.</p>}
      <div className="flex gap-3 text-xs"><button type="button" disabled={!costs.data.previous} onClick={() => setPage(p => p - 1)} className="disabled:opacity-40">Previous</button><span>Page {page}</span><button type="button" disabled={!costs.data.next} onClick={() => setPage(p => p + 1)} className="disabled:opacity-40">Next</button></div>
    </>}
    {canWrite && job.status === 'OPEN' && <div className="flex flex-wrap gap-2"><button type="button" disabled={mutation.isPending} onClick={() => choose('create')} className="rounded border border-gray-300 px-3 py-2 text-xs">Add vehicle cost</button><button type="button" disabled={mutation.isPending} onClick={() => choose('link')} className="rounded border border-gray-300 px-3 py-2 text-xs">Link existing expense</button></div>}
    {canWrite && job.status === 'OPEN' && form && <form onSubmit={event => { event.preventDefault(); if (!mutation.isPending) mutation.mutate(); }} className="space-y-2 rounded border border-gray-200 p-3 dark:border-zinc-800"><fieldset disabled={mutation.isPending} className="space-y-2">
      {form === 'create' ? <>
        <h4 className="text-xs font-bold">New vehicle cost</h4>
        {branchRestrictedInvestorCost && (
          <p role="status" className="rounded border border-amber-200 bg-amber-50 px-2.5 py-2 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
            This Vehicle is Investor-funded{lockedInvestorName ? ` (${lockedInvestorName})` : ''}. Adding new costs requires a Company-level Accountant (<code>vehicle.expense.fund</code>).
          </p>
        )}
        <InventoryAttachmentSection
          companyId={companyId}
          userId={userId}
          branchId={job.branch_id}
          value={inventory}
          onChange={setInventory}
          disabled={mutation.isPending || branchRestrictedInvestorCost}
          idPrefix="garage-stock-inv"
        />
        {!isInventoryCost && (
          <>
            <label className="block text-xs" htmlFor="stock-cost-amount">Amount</label>
            <input className={inputClass} id="stock-cost-amount" type="number" min="0.01" step="0.01" required value={amount} onChange={event => setAmount(event.target.value)} />
          </>
        )}
        <label className="block text-xs" htmlFor="stock-cost-description">Description (optional)</label>
        <input className={inputClass} id="stock-cost-description" maxLength={500} value={description} onChange={event => setDescription(event.target.value)} />
        {canChooseInvestor && <>
          <label className="block text-xs" htmlFor="stock-cost-investor">Investor, if applicable</label>
          <select
            className={inputClass}
            id="stock-cost-investor"
            value={effectiveInvestorId}
            disabled={Boolean(lockedInvestorId)}
            onChange={event => setInvestorId(event.target.value)}
          >
            {!lockedInvestorId && <option value="">Company only</option>}
            {lockedInvestorId && !investors.data?.results.some(inv => inv.id === lockedInvestorId) && (
              <option value={lockedInvestorId}>{lockedInvestorName ?? 'Vehicle Investor (Locked)'}</option>
            )}
            {investors.data?.results.filter(investor => investor.is_active).map(investor => <option value={investor.id} key={investor.id}>{investor.name}</option>)}
          </select>
          {lockedInvestorId ? (
            <p className="text-xs text-emerald-700 dark:text-emerald-300">Locked to Vehicle&apos;s Investor{lockedInvestorName ? ` (${lockedInvestorName})` : ''} for Fund-first allocation.</p>
          ) : (
            <>
              {investors.isPending && <p role="status" className="text-xs">Loading investors…</p>}
              {investors.isError && <p role="alert" className="text-xs text-red-600">Investors could not be loaded.</p>}
              <div className="flex gap-3 text-xs"><button type="button" disabled={!investors.data?.previous} onClick={() => { setInvestorId(''); setInvestorPage(p => p - 1); }} className="disabled:opacity-40">Previous</button><span>Page {investorPage}</span><button type="button" disabled={!investors.data?.next} onClick={() => { setInvestorId(''); setInvestorPage(p => p + 1); }} className="disabled:opacity-40">Next</button></div>
              <p className="text-xs text-gray-500">For Investor-funded vehicles, select the responsible Investor. Available Fund is used first.</p>
            </>
          )}
        </>}
      </> : <>
        <h4 className="text-xs font-bold">Link existing vehicle expense</h4>
        <label className="block text-xs" htmlFor="stock-cost-expense">Vehicle expense</label>
        <select className={inputClass} id="stock-cost-expense" required value={expenseId} onChange={event => setExpenseId(event.target.value)}>
          <option value="">Select expense</option>
          {expenses.data?.results.map(expense => <option key={expense.id} value={expense.id}>{expense.description} · ₹{expense.amount}</option>)}
        </select>
        {expenses.isPending && <p role="status" className="text-xs">Loading expenses…</p>}
        {expenses.isError && <p role="alert" className="text-xs text-red-600">Vehicle expenses could not be loaded.</p>}
        <div className="flex gap-3 text-xs"><button type="button" disabled={!expenses.data?.previous} onClick={() => { setExpenseId(''); setExpensePage(p => p - 1); }} className="disabled:opacity-40">Previous</button><span>Page {expensePage}</span><button type="button" disabled={!expenses.data?.next} onClick={() => { setExpenseId(''); setExpensePage(p => p + 1); }} className="disabled:opacity-40">Next</button></div>
      </>}
      {mutation.isError && <p role="alert" className="text-xs text-red-600">{mutation.error instanceof Error ? mutation.error.message : 'Could not save cost.'}</p>}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={
            (form === 'link' && !expenseId)
            || (form === 'create' && (branchRestrictedInvestorCost || (isInventoryCost && (!invCalc.totalStr || Boolean(invCalc.stockError)))))
          }
          className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40"
        >
          Save
        </button>
        <button type="button" onClick={() => setForm(null)} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button>
      </div>
    </fieldset></form>}
  </section>;
};
