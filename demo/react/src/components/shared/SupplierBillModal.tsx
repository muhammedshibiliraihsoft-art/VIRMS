import React, { useMemo, useState } from 'react';
import type { InventorySupplier, SupplierLedgerEntry } from '../../api/inventoryApi';
import { buildFormalDocumentHtml } from '../../utils/formalPrint';
import { printHtml } from '../../utils/garagePrint';
import {
  InteractiveBillShell,
  type BillPaperSize,
  type InteractiveBillRow,
} from './InteractiveBillShell';

interface Props {
  companyName?: string;
  supplier: InventorySupplier;
  entries: SupplierLedgerEntry[];
  onClose: () => void;
}

const ENTRY_LABEL: Record<SupplierLedgerEntry['entry_type'], string> = {
  PURCHASE: 'Credit Bill',
  PAYMENT: 'Payment',
  RETURN: 'Return',
};

function fmtMoney(v: string | number | null | undefined): string {
  const n = Number(v ?? '0');
  if (!Number.isFinite(n)) return '₹0.00';
  return `₹${n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export const SupplierBillModal: React.FC<Props> = ({
  companyName = 'VIRMS',
  supplier,
  entries,
  onClose,
}) => {
  const [paperSize, setPaperSize] = useState<BillPaperSize>('A4');

  const balanceNum = Number(supplier.balance_due ?? '0');
  const isUnpaid = Number.isFinite(balanceNum) && balanceNum > 0;
  const totalDiscount = useMemo(
    () =>
      entries
        .filter((e) => !e.is_reversed && e.entry_type === 'PURCHASE')
        .reduce((sum, e) => sum + Number(e.discount_amount ?? '0'), 0),
    [entries],
  );

  const rows: InteractiveBillRow[] = useMemo(
    () =>
      entries.map((entry, idx) => {
        const disc = Number(entry.discount_amount ?? '0');
        return {
          id: entry.id,
          sn: idx + 1,
          description: entry.description || entry.reference || ENTRY_LABEL[entry.entry_type],
          badge: entry.is_reversed ? `${ENTRY_LABEL[entry.entry_type]} (Rev)` : ENTRY_LABEL[entry.entry_type],
          subtext: [
            new Date(entry.effective_at).toLocaleDateString('en-IN'),
            entry.reference ? `Ref ${entry.reference}` : '',
            entry.payment_mode || '',
            disc > 0 ? `Disc ${fmtMoney(disc)}` : '',
          ].filter(Boolean).join(' · '),
          qty: '1.00',
          rate: fmtMoney(entry.amount),
          total: entry.entry_type === 'PURCHASE' ? fmtMoney(entry.amount) : `-${fmtMoney(entry.amount)}`,
          strikethrough: entry.is_reversed,
          canEdit: false,
        };
      }),
    [entries],
  );

  const executePrint = () => {
    const html = buildFormalDocumentHtml(
      {
        companyName,
        title: `Supplier Bill / Statement — ${supplier.name}`,
        subtitle: supplier.phone ? `Phone: ${supplier.phone}` : 'Shop Credit Account',
        documentCode: 'SUPPLIER-BILL',
        orientation: paperSize === 'A5' ? 'landscape' : 'portrait',
        kpis: [
          { label: 'Total Purchased', value: fmtMoney(supplier.total_purchased) },
          ...(totalDiscount > 0 ? [{ label: 'Total Discount', value: fmtMoney(totalDiscount) }] : []),
          { label: 'Total Paid', value: fmtMoney(supplier.total_paid) },
          { label: 'Returns', value: fmtMoney(supplier.total_returned) },
          { label: 'Balance Due', value: fmtMoney(supplier.balance_due) },
        ],
        sections: [
          {
            title: 'Ledger Entries',
            columns: [
              { key: 'date', label: 'Date', align: 'center', format: 'text' },
              { key: 'type', label: 'Type', align: 'center', format: 'text' },
              { key: 'details', label: 'Details / Ref', align: 'left', format: 'text' },
              { key: 'amount', label: 'Amount', align: 'right', format: 'currency' },
              { key: 'running', label: 'Balance', align: 'right', format: 'currency' },
            ],
            rows: entries.map((r) => ({
              date: new Date(r.effective_at).toLocaleDateString('en-IN'),
              type: r.is_reversed ? `${ENTRY_LABEL[r.entry_type]} (Rev)` : ENTRY_LABEL[r.entry_type],
              details: [r.description, r.reference, r.payment_mode, Number(r.discount_amount ?? 0) > 0 ? `Disc ${fmtMoney(r.discount_amount)}` : ''].filter(Boolean).join(' · ') || '—',
              amount: r.amount,
              running: r.running_balance ?? '0.00',
            })),
            totals: {
              date: 'Due',
              type: '',
              details: '',
              amount: '',
              running: supplier.balance_due,
            },
          },
        ],
      },
      paperSize === 'A5' ? 'landscape' : 'portrait',
      'color',
      paperSize,
    );
    printHtml(html);
  };

  return (
    <InteractiveBillShell
      title={`Supplier Bill — ${supplier.name}`}
      documentCode={`SUP-${supplier.id.slice(0, 8).toUpperCase()}`}
      directionBadge="IN"
      statusLabel={isUnpaid ? 'UNPAID' : 'SETTLED'}
      isUnpaid={isUnpaid}
      metaItems={[
        { label: 'Supplier', value: supplier.name },
        ...(supplier.phone ? [{ label: 'Phone', value: supplier.phone }] : []),
        ...(supplier.branch_name ? [{ label: 'Branch', value: supplier.branch_name }] : []),
      ]}
      paperSize={paperSize}
      onPaperSizeChange={setPaperSize}
      rows={rows}
      emptyText="No supplier bills or payments recorded yet."
      paymentSummary={`Returns: ${fmtMoney(supplier.total_returned)}${totalDiscount > 0 ? ` · Discounts saved: ${fmtMoney(totalDiscount)}` : ''}`}
      totals={[
        ...(totalDiscount > 0 ? [{ label: 'Discount', value: fmtMoney(totalDiscount) }] : []),
        { label: 'Purchased', value: fmtMoney(supplier.total_purchased), emphasize: true },
        { label: 'Paid', value: fmtMoney(supplier.total_paid) },
        { label: 'Due', value: fmtMoney(supplier.balance_due), danger: isUnpaid },
      ]}
      onQuickPrint={executePrint}
      onClose={onClose}
    />
  );
};
