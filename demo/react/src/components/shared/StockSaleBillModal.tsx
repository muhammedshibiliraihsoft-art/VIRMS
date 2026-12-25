import React, { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { garageApi } from '../../api/garageApi';
import {
  phase5Api,
  phase5Mutation,
  type Phase5Expense,
  type Phase5Purchase,
  type Phase5Sale,
  type Phase5Vehicle,
  type VehicleFinancialPosition,
} from '../../api/phase5Api';
import {
  buildFormalDocumentHtml,
  buildVehicleCustomerPrintSpec,
  buildVehicleOfficePrintSpec,
} from '../../utils/formalPrint';
import { printHtml } from '../../utils/garagePrint';
import {
  InteractiveBillShell,
  type BillCopyMode,
  type BillPaperSize,
  type InteractiveBillRow,
} from './InteractiveBillShell';

interface Props {
  companyId: string;
  companyName?: string;
  userId: string;
  vehicle: Phase5Vehicle;
  purchase: Phase5Purchase | null;
  financialPosition: VehicleFinancialPosition | null;
  expenses: Phase5Expense[];
  sale: Phase5Sale | null;
  canVehicleWrite: boolean;
  canAccountingWrite: boolean;
  formatDate?: (value: string) => string;
  onConfirmSale?: () => void;
  onClose: () => void;
}

function fmtMoney(v: string | number | null | undefined): string {
  const n = Number(v ?? '0');
  if (!Number.isFinite(n)) return '₹0.00';
  return `₹${n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export const StockSaleBillModal: React.FC<Props> = ({
  companyId,
  companyName = 'VIRMS',
  userId,
  vehicle,
  purchase,
  financialPosition,
  expenses,
  sale,
  canVehicleWrite,
  canAccountingWrite,
  formatDate,
  onConfirmSale,
  onClose,
}) => {
  const queryClient = useQueryClient();
  const [copyMode, setCopyMode] = useState<BillCopyMode>('customer');
  const [paperSize, setPaperSize] = useState<BillPaperSize>('A5');
  const fmtDate = formatDate ?? ((v: string) => v.slice(0, 10));

  const openStockJobQuery = useQuery({
    queryKey: ['garage', userId, companyId, 'vehicle-open-stock-job', vehicle.id],
    queryFn: async ({ signal }) => {
      const page = await garageApi.jobs(companyId, 1, signal, {
        context: 'STOCK',
        status: 'OPEN',
        search: vehicle.registration,
      });
      return page.results.find((row) => row.vehicle_id === vehicle.id) ?? null;
    },
    enabled: Boolean(companyId && vehicle.id),
    retry: false,
  });

  const refreshAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['phase5', userId, companyId] }),
      queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId] }),
    ]);
  };

  const activeExpenses = useMemo(() => expenses.filter((e) => !e.is_reversed), [expenses]);
  const rows: InteractiveBillRow[] = useMemo(() => {
    const out: InteractiveBillRow[] = [];
    if (copyMode === 'office' && purchase) {
      out.push({
        id: `purchase-${purchase.id}`,
        sn: out.length + 1,
        description: `Vehicle Purchase — ${purchase.seller_name}`,
        badge: 'Acquisition',
        qty: '1.00',
        rate: fmtMoney(purchase.purchase_cost),
        officeCost: fmtMoney(purchase.purchase_cost),
        officeProfit: '—',
        total: fmtMoney(purchase.purchase_cost),
        canEdit: false,
      });
    } else if (sale) {
      out.push({
        id: `sale-${sale.id}`,
        sn: out.length + 1,
        description: `Vehicle Sale — ${vehicle.registration} · ${vehicle.model}`,
        badge: 'Sale',
        qty: '1.00',
        rate: fmtMoney(sale.sale_price),
        officeCost: purchase ? fmtMoney(purchase.purchase_cost) : '—',
        officeProfit: financialPosition?.confirmed_result ? fmtMoney(financialPosition.confirmed_result.result_amount) : '—',
        total: fmtMoney(sale.sale_price),
        canEdit: false,
      });
    }
    for (const exp of activeExpenses) {
      const qtyNum = Number(exp.inventory_quantity ?? '1');
      const safeQty = Number.isFinite(qtyNum) ? qtyNum : 1;
      const isInv = Boolean(exp.inventory_product_id || exp.inventory_product_name);
      const retailUnit = exp.inventory_retail_unit_price ?? (exp.inventory_price_type === 'RETAIL' ? exp.inventory_unit_price : null);
      const fitting = Number(exp.fitting_charge ?? '0');
      const safeFit = Number.isFinite(fitting) ? fitting : 0;
      const displayTotal = isInv && retailUnit ? Number(retailUnit) * safeQty + safeFit : Number(exp.amount);
      const displayRate = isInv && retailUnit ? Number(retailUnit) : Number(exp.amount) / safeQty;
      const profitVal = displayTotal - Number(exp.amount);

      out.push({
        id: exp.id,
        sn: out.length + 1,
        description: exp.inventory_product_name || exp.description || exp.category_name || 'Expense',
        badge: exp.category_name || (exp.garage_job_status === 'COMPLETED' ? 'Job Completed' : null),
        subtext: [
          exp.effective_at ? fmtDate(exp.effective_at) : '',
          safeFit > 0 ? `Fitting ${fmtMoney(safeFit)}` : '',
        ].filter(Boolean).join(' · ') || null,
        qty: safeQty.toFixed(2),
        rate: fmtMoney(displayRate),
        officeCost: fmtMoney(exp.amount),
        officeProfit: fmtMoney(profitVal),
        total: fmtMoney(copyMode === 'office' ? exp.amount : displayTotal),
        canEdit: canVehicleWrite && canAccountingWrite && !exp.stock_returned && exp.garage_job_status !== 'COMPLETED',
        editAmount: exp.amount,
        onSaveEdit: async ({ amount, reason }) => {
          await phase5Mutation<unknown>(
            companyId,
            userId,
            'vehicle-management',
            `expenses/${exp.id}/corrections/`,
            { amount, reason: reason || 'Bill expense updated' },
            'POST',
          );
          await refreshAll();
        },
      });
    }
    return out;
  }, [activeExpenses, canAccountingWrite, canVehicleWrite, companyId, copyMode, financialPosition, fmtDate, purchase, sale, userId, vehicle]);

  const currentNet = sale
    ? sale.sale_price
    : activeExpenses.reduce((sum, e) => sum + Number(e.amount ?? '0'), 0).toFixed(2);
  const currentDiscount = sale?.discount_amount ?? '0.00';
  const currentDiscountReason = sale?.discount_reason ?? '';
  const receivedNum = sale ? Number(sale.net_received ?? '0') : 0;
  const receivableNum = sale ? Number(sale.receivable ?? '0') : 0;
  const isUnpaid = Boolean(sale && Number.isFinite(receivableNum) && receivableNum > 0);
  const grossNum = Number(currentNet) + Number(currentDiscount);

  const paymentSummary = useMemo(() => {
    if (!sale) return 'Estimate only — no confirmed sale yet.';
    const recs = sale.receipts ?? [];
    if (recs.length === 0) return 'No buyer payments recorded yet.';
    return `Payments: ${recs.map((r) => `${r.reference || 'Receipt'} (${fmtMoney(r.amount)})`).join(' · ')}`;
  }, [sale]);

  const executePrint = () => {
    const printInput = {
      companyName,
      vehicle,
      purchase,
      financialPosition,
      expenses,
      sale,
      formatDate: fmtDate,
    };
    const spec =
      copyMode === 'office'
        ? buildVehicleOfficePrintSpec(printInput)
        : buildVehicleCustomerPrintSpec(printInput);
    const html = buildFormalDocumentHtml(spec, 'landscape', 'color', paperSize);
    printHtml(html);
  };

  const openStockJob = openStockJobQuery.data ?? null;
  const handoverPending = Boolean(sale && !sale.is_handed_over);

  return (
    <InteractiveBillShell
      title={sale ? (copyMode === 'office' ? 'Sale Bill (Office Copy)' : 'Sale Bill') : 'Estimate Bill'}
      documentCode={sale ? `SALE-${sale.id.slice(0, 8).toUpperCase()}` : `EST-${vehicle.id.slice(0, 8).toUpperCase()}`}
      directionBadge="OUT"
      statusLabel={sale ? (isUnpaid ? 'UNPAID' : sale.is_handed_over ? 'PAID · HANDED OVER' : 'PAID · PENDING HANDOVER') : 'ESTIMATE'}
      isUnpaid={isUnpaid}
      metaItems={[
        { label: 'Vehicle', value: `${vehicle.registration} · ${vehicle.model}` },
        { label: 'Buyer', value: sale ? `${sale.buyer_name}${sale.buyer_phone ? ` (${sale.buyer_phone})` : ''}` : 'Not sold yet' },
        { label: 'Branch', value: sale?.branch_name ?? vehicle.branch_name },
        ...(sale ? [{ label: 'Date', value: fmtDate(sale.sold_at) }] : []),
      ]}
      allowCopySwitch
      copyMode={copyMode}
      onCopyModeChange={setCopyMode}
      paperSize={paperSize}
      onPaperSizeChange={setPaperSize}
      rows={rows}
      emptyText="No expenses or sale items recorded yet."
      internalBanner="INTERNAL OFFICE COPY — INCLUDES WHOLESALE COST, PROFIT & INVESTOR SHARE"
      paymentSummary={paymentSummary}
      discount={
        sale
          ? {
              currentDiscount,
              currentReason: currentDiscountReason,
              currentNetAmount: sale.sale_price,
              netLabel: 'Sale Price',
              disabled: !canVehicleWrite || !canAccountingWrite,
              disabledHint: !canVehicleWrite || !canAccountingWrite ? 'Read-only access.' : undefined,
              onApply: async ({ discountAmount, discountReason, newNetAmount }) => {
                if (Number(newNetAmount) <= 0) {
                  throw new Error('Net sale price must be greater than zero.');
                }
                if (Number(newNetAmount) < receivedNum) {
                  throw new Error(`Net sale price cannot be less than already received (${fmtMoney(receivedNum)}).`);
                }
                await phase5Mutation<unknown>(
                  companyId,
                  userId,
                  'vehicle-management',
                  `sales/${sale.id}/corrections/`,
                  {
                    sale_price: newNetAmount,
                    discount_amount: discountAmount,
                    discount_reason: discountReason,
                    reason: discountReason || 'Bill discount applied',
                  },
                  'POST',
                );
                await refreshAll();
              },
            }
          : undefined
      }
      totals={[
        ...(Number(currentDiscount) > 0 ? [{ label: 'Gross', value: fmtMoney(grossNum) }] : []),
        { label: 'Discount', value: fmtMoney(currentDiscount) },
        { label: sale ? 'Net Sale' : 'Estimate', value: fmtMoney(currentNet), emphasize: true },
        { label: 'Received', value: fmtMoney(receivedNum) },
        { label: 'Balance', value: sale ? fmtMoney(receivableNum) : '—', danger: isUnpaid },
      ]}
      extraFooterAction={
        !sale && purchase && onConfirmSale && canVehicleWrite ? (
          <button
            type="button"
            onClick={() => { onClose(); onConfirmSale(); }}
            className="rounded-md border border-[var(--theme-primary)]/40 bg-[var(--theme-primary)]/10 px-2.5 py-1 text-[10px] font-bold text-[var(--theme-primary)] cursor-pointer"
          >
            Confirm Sale…
          </button>
        ) : undefined
      }
      onQuickPrint={executePrint}
      printConfirm={
        openStockJob || handoverPending
          ? {
              hasOpenJob: Boolean(openStockJob),
              jobLabel: openStockJob
                ? `Mark Stock garage job (${openStockJob.vehicle_registration}) as Completed`
                : undefined,
              hasHandoverPending: handoverPending,
              handoverLabel: 'Mark handed over?',
              unpaidWarning: isUnpaid
                ? `Warning: Unpaid balance — ${fmtMoney(sale?.receivable)} due. Completing work or handover does not record payment.`
                : null,
              unsoldActionLabel: 'Confirm Sale…',
              onUnsoldAction: !sale && purchase && onConfirmSale ? onConfirmSale : undefined,
              onConfirm: async ({ completeJob, markHandedOver }) => {
                if (completeJob && openStockJob) {
                  await garageApi.setStatus(
                    companyId,
                    userId,
                    openStockJob.id,
                    'COMPLETED',
                    openStockJob.status_version,
                  );
                }
                if (markHandedOver && sale) {
                  await phase5Api.recordSaleHandover(companyId, userId, sale.id, {});
                }
                await refreshAll();
              },
            }
          : undefined
      }
      onClose={onClose}
    />
  );
};
