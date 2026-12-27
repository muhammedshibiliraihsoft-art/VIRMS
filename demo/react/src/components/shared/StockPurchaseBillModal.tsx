import React, { useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { phase5Mutation, type Phase5Purchase, type Phase5Vehicle } from '../../api/phase5Api';
import { buildFormalDocumentHtml, buildSellerPurchaseReceiptSpec } from '../../utils/formalPrint';
import { printHtml } from '../../utils/garagePrint';
import {
  InteractiveBillShell,
  type BillPaperSize,
  type InteractiveBillRow,
} from './InteractiveBillShell';

interface Props {
  companyId: string;
  companyName?: string;
  userId: string;
  vehicle: Phase5Vehicle;
  purchase: Phase5Purchase;
  canVehicleWrite: boolean;
  canAccountingWrite: boolean;
  formatDate?: (value: string) => string;
  onClose: () => void;
}

function fmtMoney(v: string | number | null | undefined): string {
  const n = Number(v ?? '0');
  if (!Number.isFinite(n)) return '₹0.00';
  return `₹${n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export const StockPurchaseBillModal: React.FC<Props> = ({
  companyId,
  companyName = 'VIRMS',
  userId,
  vehicle,
  purchase,
  canVehicleWrite,
  canAccountingWrite,
  formatDate,
  onClose,
}) => {
  const queryClient = useQueryClient();
  const [paperSize, setPaperSize] = useState<BillPaperSize>('A5');
  const fmtDate = formatDate ?? ((v: string) => v.slice(0, 10));

  const currentCost = Number(purchase.purchase_cost);
  const currentDiscount = purchase.discount_amount ?? '0.00';
  const currentDiscountReason = purchase.discount_reason ?? '';
  const paidNum = Number(purchase.seller_paid ?? '0');
  const payableNum = Number(purchase.seller_payable ?? '0');
  const isUnpaid = Number.isFinite(payableNum) && payableNum > 0;
  const grossNum = currentCost + Number(currentDiscount);

  const rows: InteractiveBillRow[] = useMemo(() => {
    const out: InteractiveBillRow[] = [
      {
        id: `acq-${purchase.id}`,
        sn: 1,
        description: `Vehicle Acquisition — ${vehicle.registration} · ${vehicle.model}`,
        badge: 'Purchase',
        subtext: `Seller: ${purchase.seller_name}${purchase.seller_phone ? ` (${purchase.seller_phone})` : ''}`,
        qty: '1.00',
        rate: fmtMoney(grossNum),
        total: fmtMoney(purchase.purchase_cost),
        canEdit: canVehicleWrite && canAccountingWrite,
        editAmount: purchase.purchase_cost,
        onSaveEdit: async ({ amount, reason }) => {
          await phase5Mutation<unknown>(
            companyId,
            userId,
            'vehicle-management',
            `purchases/${purchase.id}/corrections/`,
            {
              purchase_cost: amount,
              reason: reason || 'Purchase bill updated',
            },
            'POST',
          );
          await queryClient.invalidateQueries({ queryKey: ['phase5', userId, companyId] });
        },
      },
    ];
    (purchase.payments ?? []).forEach((p, idx) => {
      out.push({
        id: `pay-${p.id}`,
        sn: idx + 2,
        description: `Seller Payment — ${p.reference || 'Installment'}`,
        badge: p.payment_kind ?? 'PAYMENT',
        subtext: fmtDate(p.effective_at),
        qty: '1.00',
        rate: fmtMoney(p.amount),
        total: `-${fmtMoney(p.amount)}`,
        canEdit: false,
      });
    });
    return out;
  }, [canAccountingWrite, canVehicleWrite, companyId, fmtDate, grossNum, purchase, queryClient, userId, vehicle]);

  const executePrint = () => {
    const spec = buildSellerPurchaseReceiptSpec({
      companyName,
      vehicle,
      purchase,
      formatDate: fmtDate,
    });
    const html = buildFormalDocumentHtml(spec, 'landscape', 'color', paperSize);
    printHtml(html);
  };

  return (
    <InteractiveBillShell
      title="Purchase Bill"
      documentCode={`PUR-${purchase.id.slice(0, 8).toUpperCase()}`}
      directionBadge="IN"
      statusLabel={isUnpaid ? 'UNPAID' : 'PAID'}
      isUnpaid={isUnpaid}
      metaItems={[
        { label: 'Vehicle', value: `${vehicle.registration} · ${vehicle.model}` },
        { label: 'Seller', value: `${purchase.seller_name}${purchase.seller_phone ? ` (${purchase.seller_phone})` : ''}` },
        { label: 'Branch', value: vehicle.branch_name },
        { label: 'Date', value: fmtDate(purchase.purchased_at) },
      ]}
      paperSize={paperSize}
      onPaperSizeChange={setPaperSize}
      rows={rows}
      emptyText="No purchase record found."
      paymentSummary={`Funding: Investor ${fmtMoney(purchase.investor_fund_amount)} · Company ${fmtMoney(purchase.running_capital_amount)}`}
      discount={{
        currentDiscount,
        currentReason: currentDiscountReason,
        currentNetAmount: purchase.purchase_cost,
        netLabel: 'Purchase Cost',
        disabled: !canVehicleWrite || !canAccountingWrite,
        disabledHint: !canVehicleWrite || !canAccountingWrite ? 'Read-only access.' : undefined,
        onApply: async ({ discountAmount, discountReason, newNetAmount }) => {
          if (Number(newNetAmount) <= 0) {
            throw new Error('Net purchase cost must be greater than zero.');
          }
          if (Number(newNetAmount) < paidNum) {
            throw new Error(`Net purchase cost cannot be less than already paid to seller (${fmtMoney(paidNum)}).`);
          }
          await phase5Mutation<unknown>(
            companyId,
            userId,
            'vehicle-management',
            `purchases/${purchase.id}/corrections/`,
            {
              purchase_cost: newNetAmount,
              discount_amount: discountAmount,
              discount_reason: discountReason,
              reason: discountReason || 'Bill discount applied',
            },
            'POST',
          );
          await queryClient.invalidateQueries({ queryKey: ['phase5', userId, companyId] });
        },
      }}
      totals={[
        ...(Number(currentDiscount) > 0 ? [{ label: 'Gross', value: fmtMoney(grossNum) }] : []),
        { label: 'Discount', value: fmtMoney(currentDiscount) },
        { label: 'Net Cost', value: fmtMoney(purchase.purchase_cost), emphasize: true },
        { label: 'Paid', value: fmtMoney(paidNum) },
        { label: 'Due', value: fmtMoney(payableNum), danger: isUnpaid },
      ]}
      onQuickPrint={executePrint}
      onClose={onClose}
    />
  );
};
