import { escapeHtml, printHtml } from './garagePrint';
import type { Phase5Purchase, Phase5Vehicle } from '../api/phase5Api';

export type FormalPrintOrientation = 'portrait' | 'landscape';
export type FormalPrintColorMode = 'color' | 'bw';

export interface FormalPrintColumn {
  key: string;
  label: string;
  align?: 'left' | 'center' | 'right';
  format?: 'text' | 'currency' | 'number';
}

export interface FormalPrintSection {
  title?: string;
  columns: FormalPrintColumn[];
  rows: Array<Record<string, string | number | null | undefined>>;
  totals?: Record<string, string | number | null | undefined> | null;
}

export interface FormalDocumentSpec {
  companyName: string;
  branchName?: string;
  investorName?: string;
  title: string;
  subtitle?: string;
  documentCode?: string;
  generatedAt?: string;
  orientation?: FormalPrintOrientation;
  metadata?: Array<{ label: string; value: string }>;
  kpis?: Array<{ label: string; value: string }>;
  sections: FormalPrintSection[];
  notes?: string[];
  signatures?: string[];
}

export function formatFormalINR(value: string | number | null | undefined): string {
  if (value === undefined || value === null || value === '') return '—';
  const num = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(num)) return String(value);
  const sign = num < 0 ? '-' : '';
  return `${sign}₹${Math.abs(num).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatFormalCell(
  value: string | number | null | undefined,
  format?: 'text' | 'currency' | 'number',
): string {
  if (value === undefined || value === null || value === '') return '—';
  if (format === 'currency') return formatFormalINR(value);
  if (format === 'number') {
    const num = typeof value === 'number' ? value : Number(value);
    return Number.isFinite(num) ? num.toLocaleString('en-IN') : String(value);
  }
  return String(value);
}

function getColorCellHtml(
  col: FormalPrintColumn,
  rawVal: string | number | null | undefined,
  colorMode: FormalPrintColorMode,
): { cls: string; html: string } {
  const formatted = escapeHtml(formatFormalCell(rawVal, col.format));
  if (colorMode === 'bw') {
    return { cls: `align-${col.align ?? 'left'}`, html: formatted };
  }
  const str = String(rawVal ?? '').trim();
  const lower = str.toLowerCase();
  const isProfitCol =
    col.key.includes('profit') ||
    col.key === 'available' ||
    col.key === 'net_balance';
  if (str.startsWith('-') && (col.format === 'currency' || isProfitCol)) {
    return { cls: `align-${col.align ?? 'left'} tone-loss`, html: formatted };
  }
  if (isProfitCol && str !== '' && str !== '—' && !/^0(?:\.00)?$/.test(str) && !/pending/i.test(str)) {
    const num = Number(str.replace(/,/g, ''));
    if (Number.isFinite(num) && num > 0) {
      return { cls: `align-${col.align ?? 'left'} tone-profit`, html: formatted };
    }
  }
  if (col.key === 'status' || col.key === 'entry_type' || col.key === 'stage') {
    let badgeCls = 'badge-neutral';
    if (['sold', 'completed', 'active', 'paid', 'income', 'sale'].some((k) => lower.includes(k))) {
      badgeCls = 'badge-green';
    } else if (['in stock', 'open', 'in work', 'purchased', 'purchase'].some((k) => lower.includes(k))) {
      badgeCls = 'badge-blue';
    } else if (['unsold', 'pending', 'partial', 'expense'].some((k) => lower.includes(k))) {
      badgeCls = 'badge-amber';
    } else if (['inactive', 'unpaid', 'cancelled', 'loss'].some((k) => lower.includes(k))) {
      badgeCls = 'badge-red';
    }
    return {
      cls: `align-${col.align ?? 'left'}`,
      html: `<span class="status-badge ${badgeCls}">${formatted}</span>`,
    };
  }
  return { cls: `align-${col.align ?? 'left'}`, html: formatted };
}

export function buildFormalDocumentHtml(
  spec: FormalDocumentSpec,
  overrideOrientation?: FormalPrintOrientation,
  colorMode: FormalPrintColorMode = 'color',
): string {
  const orientation = overrideOrientation ?? spec.orientation ?? 'landscape';
  const logoSrc =
    typeof window !== 'undefined' && window.location?.origin
      ? `${window.location.origin}/receipt-jeep.png`
      : '/receipt-jeep.png';
  const generatedLabel =
    spec.generatedAt ??
    new Date().toLocaleString('en-IN', {
      dateStyle: 'medium',
      timeStyle: 'short',
    });

  const metadataHtml =
    spec.metadata && spec.metadata.length > 0
      ? `<div class="meta-grid">${spec.metadata
          .map(
            (m) =>
              `<div class="meta-cell"><span class="meta-label">${escapeHtml(m.label)}</span><span class="meta-value">${escapeHtml(m.value)}</span></div>`,
          )
          .join('')}</div>`
      : '';

  const kpiHtml =
    spec.kpis && spec.kpis.length > 0
      ? `<div class="kpi-grid">${spec.kpis
          .map(
            (k) =>
              `<div class="kpi-box"><div class="kpi-label">${escapeHtml(k.label)}</div><div class="kpi-value">${escapeHtml(k.value)}</div></div>`,
          )
          .join('')}</div>`
      : '';

  const sectionsHtml = spec.sections
    .map((sec) => {
      const heading = sec.title
        ? `<h2 class="section-title">${escapeHtml(sec.title)}</h2>`
        : '';
      const thead = `<thead><tr>${sec.columns
        .map(
          (c) =>
            `<th class="align-${c.align ?? 'left'}">${escapeHtml(c.label)}</th>`,
        )
        .join('')}</tr></thead>`;
      const tbody =
        sec.rows.length === 0
          ? `<tbody><tr><td colspan="${Math.max(1, sec.columns.length)}" class="empty-cell">No records found.</td></tr></tbody>`
          : `<tbody>${sec.rows
              .map(
                (row) =>
                  `<tr>${sec.columns
                    .map((c) => {
                      const cell = getColorCellHtml(c, row[c.key], colorMode);
                      return `<td class="${cell.cls}">${cell.html}</td>`;
                    })
                    .join('')}</tr>`,
              )
              .join('')}</tbody>`;
      const tfoot = sec.totals
        ? `<tfoot><tr>${sec.columns
            .map(
              (c) =>
                `<td class="align-${c.align ?? 'left'}">${escapeHtml(
                  formatFormalCell(sec.totals?.[c.key], c.format),
                )}</td>`,
            )
            .join('')}</tr></tfoot>`
        : '';
      return `<section class="doc-section">${heading}<table>${thead}${tbody}${tfoot}</table></section>`;
    })
    .join('');

  const notesHtml =
    spec.notes && spec.notes.length > 0
      ? `<div class="notes-box">${spec.notes
          .map((n) => `<p>${escapeHtml(n)}</p>`)
          .join('')}</div>`
      : '';

  const signaturesHtml =
    spec.signatures && spec.signatures.length > 0
      ? `<div class="sig-grid">${spec.signatures
          .map(
            (s) =>
              `<div class="sig-box"><div class="sig-line"></div><div class="sig-label">${escapeHtml(s)}</div></div>`,
          )
          .join('')}</div>`
      : '';

  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>${escapeHtml(spec.title)}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Malayalam:wght@400;500;600;700&family=Outfit:wght@400;500;600;700;800&display=swap" rel="stylesheet" />
  <style>
    @page { size: A4 ${orientation}; margin: 8mm; }
    * { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    html, body {
      margin: 0;
      padding: 0;
      background: #ffffff;
      color: #000000;
      font-family: 'Outfit', 'Noto Sans Malayalam', system-ui, -apple-system, sans-serif;
      font-size: 10.5px;
      line-height: 1.38;
    }
    .sheet {
      width: 100%;
      background: #ffffff;
      color: #000000;
      border: 1.5px solid #000000;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    .doc-header {
      display: grid;
      grid-template-columns: 32% 1fr;
      align-items: center;
      padding: 12px 20px 10px;
      border-bottom: 1.5px solid #000000;
    }
    .logo-wrap {
      display: flex;
      align-items: center;
      justify-content: flex-start;
    }
    .header-logo {
      max-height: 82px;
      max-width: 100%;
      width: auto;
      object-fit: contain;
      filter: contrast(1.06);
    }
    .company-center {
      text-align: center;
      padding-right: 12%;
    }
    .company-name {
      font-size: 26px;
      font-weight: 800;
      letter-spacing: 0.03em;
      text-transform: uppercase;
      margin: 0;
      line-height: 1.08;
    }
    .branch-sub {
      font-size: 11px;
      font-weight: 500;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      color: #27272a;
      margin-top: 3px;
    }
    .meta-bar {
      display: grid;
      grid-template-columns: 1.2fr 1.1fr 0.9fr;
      border-bottom: 1.5px solid #000000;
      font-size: 10.5px;
    }
    .meta-bar-cell {
      padding: 7px 12px;
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
    }
    .meta-bar-cell.meta-bar-center {
      justify-content: center;
      text-align: center;
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      border-left: 1px solid #000000;
      border-right: 1px solid #000000;
    }
    .meta-bar-cell.meta-bar-right {
      justify-content: space-between;
      gap: 10px;
    }
    .meta-bar-label {
      font-size: 8px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: #52525b;
    }
    .meta-bar-value {
      font-weight: 700;
      color: #09090b;
      font-variant-numeric: tabular-nums;
    }
    .meta-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
      border-bottom: 1px solid #d4d4d8;
      background: #ffffff;
    }
    .meta-cell {
      padding: 5px 8px;
      border-right: 1px solid #000000;
      border-bottom: 1px solid #000000;
      display: flex;
      flex-direction: column;
      gap: 1px;
    }
    .meta-label {
      font-size: 9px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }
    .meta-value {
      font-size: 10.5px;
      font-weight: 600;
    }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
      gap: 8px;
      margin-bottom: 12px;
    }
    .kpi-box {
      border: 1px solid #000000;
      padding: 6px 9px;
      background: #ffffff;
    }
    .kpi-label {
      font-size: 9px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }
    .kpi-value {
      font-size: 13px;
      font-weight: 800;
      margin-top: 2px;
      font-variant-numeric: tabular-nums;
    }
    .doc-section {
      margin-bottom: 12px;
    }
    td.tone-profit { color: #15803d; background: #f0fdf4; font-weight: 700; }
    td.tone-loss { color: #b91c1c; background: #fef2f2; font-weight: 700; }
    .status-badge { display: inline-block; padding: 1px 6px; border-radius: 999px; font-size: 9px; font-weight: 700; }
    .badge-green { background: #dcfce7; color: #15803d; border: 1px solid #86efac; }
    .badge-blue { background: #dbeafe; color: #1d4ed8; border: 1px solid #93c5fd; }
    .badge-amber { background: #fef3c7; color: #b45309; border: 1px solid #fcd34d; }
    .badge-red { background: #fee2e2; color: #b91c1c; border: 1px solid #fca5a5; }
    .badge-neutral { background: #f4f4f5; color: #3f3f46; border: 1px solid #d4d4d8; }
    ${
      colorMode === 'color'
        ? `
    .doc-header { border-bottom-color: #000000; }
    .company-name { color: #000000; }
    .branch-sub { color: #27272a; }
    .kpi-box { border-color: #d4d4d8; background: #fafafa; border-radius: 0; }
    .kpi-label { color: #52525b; }
    .kpi-value { color: #09090b; }
    .section-title { color: #09090b; border-left: none; padding-left: 0; }
    `
        : ''
    }
    .section-title {
      font-size: 11px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      margin: 0 0 5px;
      border-bottom: 1px solid #000000;
      padding-bottom: 3px;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      border: 1.5px solid #000000;
      font-variant-numeric: tabular-nums;
    }
    thead { display: table-header-group; }
    tr { break-inside: avoid; page-break-inside: avoid; }
    th, td {
      border: 1px solid #000000;
      padding: 5px 7px;
      font-size: 10.5px;
      vertical-align: top;
      background: #ffffff;
      color: #000000;
    }
    th {
      font-size: 9.5px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.03em;
      border-bottom: 1.5px solid #000000;
    }
    tfoot td {
      font-weight: 800;
      border-top: 1.5px solid #000000;
    }
    .align-left { text-align: left; }
    .align-center { text-align: center; }
    .align-right { text-align: right; }
    .empty-cell { text-align: center; padding: 14px; font-style: italic; }
    .notes-box {
      border: 1px solid #000000;
      padding: 6px 9px;
      margin-top: 8px;
      font-size: 9.5px;
    }
    .notes-box p { margin: 2px 0; }
    .sig-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 24px;
      padding: 26px 22px 14px;
      border-top: 1px solid #d4d4d8;
      break-inside: avoid;
    }
    .sig-box { text-align: center; }
    .sig-line {
      border-top: 1px solid #a1a1aa;
      margin: 0 auto 5px;
      width: 68%;
    }
    .sig-label {
      font-size: 9.5px;
      font-weight: 600;
      color: #3f3f46;
    }
    .doc-footer {
      padding: 6px 14px;
      border-top: 1px solid #e4e4e7;
      background: #fafafa;
      display: flex;
      justify-content: space-between;
      font-size: 8.5px;
      color: #52525b;
    }
  </style>
</head>
<body>
  <main class="sheet">
    <header class="doc-header">
      <div class="logo-wrap">
        <img class="header-logo" src="${escapeHtml(logoSrc)}" alt="${escapeHtml(spec.companyName)}" />
      </div>
      <div class="company-center">
        <h1 class="company-name">${escapeHtml(spec.companyName)}</h1>
        ${spec.branchName ? `<div class="branch-sub">BRANCH: ${escapeHtml(spec.branchName)}</div>` : ''}
        ${spec.investorName ? `<div class="branch-sub">INVESTOR: ${escapeHtml(spec.investorName)}</div>` : ''}
      </div>
    </header>
    <div class="meta-bar">
      <div class="meta-bar-cell">
        <span class="meta-bar-label">Details</span>
        <span class="meta-bar-value">${escapeHtml(spec.subtitle || spec.branchName || spec.companyName)}</span>
      </div>
      <div class="meta-bar-cell meta-bar-center">${escapeHtml(spec.title)}</div>
      <div class="meta-bar-cell meta-bar-right">
        <div><div class="meta-bar-label">Ref No</div><div class="meta-bar-value">${escapeHtml(spec.documentCode || '—')}</div></div>
        <div><div class="meta-bar-label">Date</div><div class="meta-bar-value">${escapeHtml(generatedLabel.split(',')[0])}</div></div>
      </div>
    </div>
    ${metadataHtml}
    ${kpiHtml}
    ${sectionsHtml}
    ${notesHtml}
    ${signaturesHtml}
    <footer class="doc-footer">
      <span>Generated: ${escapeHtml(generatedLabel)}</span>
      <span>VIRMS Official Statement</span>
    </footer>
  </main>
</body>
</html>`;
}

export function printFormalDocument(
  spec: FormalDocumentSpec,
  orientation?: FormalPrintOrientation,
): void {
  printHtml(buildFormalDocumentHtml(spec, orientation));
}

function escapeCsvCell(raw: string): string {
  const safe = /^[=+\-@\t\r]/.test(raw) && !/^-\d/.test(raw) ? `'${raw}` : raw;
  if (/[",\n\r]/.test(safe)) {
    return `"${safe.replace(/"/g, '""')}"`;
  }
  return safe;
}

export function buildFormalCsv(sections: FormalPrintSection[]): string {
  const lines: string[] = [];
  sections.forEach((sec, idx) => {
    if (idx > 0) lines.push('');
    if (sec.title) lines.push(escapeCsvCell(sec.title));
    lines.push(sec.columns.map((c) => escapeCsvCell(c.label)).join(','));
    for (const row of sec.rows) {
      lines.push(
        sec.columns
          .map((c) => escapeCsvCell(formatFormalCell(row[c.key], c.format)))
          .join(','),
      );
    }
    if (sec.totals) {
      lines.push(
        sec.columns
          .map((c) => escapeCsvCell(formatFormalCell(sec.totals?.[c.key], c.format)))
          .join(','),
      );
    }
  });
  return `\uFEFF${lines.join('\r\n')}`;
}

export function downloadFormalCsv(filename: string, sections: FormalPrintSection[]): void {
  const csv = buildFormalCsv(sections);
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename.endsWith('.csv') ? filename : `${filename}.csv`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 500);
}

export interface VehicleDualPrintInput {
  companyName?: string;
  vehicle: {
    id: string;
    registration: string;
    model: string;
    branch_name: string;
    is_sold: boolean;
  };
  purchase?: {
    purchase_cost: string;
    investor_id: string | null;
    investor_fund_amount: string;
    running_capital_amount: string;
    investor_share_percentage_snapshot?: string | null;
    purchased_at: string;
  } | null;
  financialPosition?: {
    purchase_cost: string;
    vehicle_expense_cost: string;
    total_vehicle_cost: string;
    investor_fund_cost: string;
    running_capital_cost: string;
    sale_price: string | null;
    actual_net_collection: string;
    buyer_receivable: string | null;
    calculated_result: string | null;
    investor_share_percentage_snapshot: string | null;
    investor_responsibility?: { investor_name: string | null } | null;
  } | null;
  expenses: Array<{
    effective_at: string;
    description: string;
    amount: string;
    net_paid: string;
    is_reversed?: boolean;
    inventory_product_id?: string | null;
    inventory_product_name?: string | null;
    inventory_quantity?: string | null;
    inventory_price_type?: 'PURCHASE' | 'RETAIL' | null;
    inventory_unit_price?: string | null;
    inventory_purchase_unit_price?: string | null;
    inventory_retail_unit_price?: string | null;
    fitting_charge?: string;
  }>;
  sale?: {
    id: string;
    branch_name: string;
    sale_price: string;
    buyer_name: string;
    buyer_phone: string;
    sold_at: string;
    net_received: string;
    receivable: string;
    refund_payable: string;
    receipts?: Array<{ amount: string; reference: string; effective_at: string }>;
  } | null;
  formatDate?: (value: string) => string;
}

function resolveExpenseRetailUnit(exp: VehicleDualPrintInput['expenses'][number]): string | null {
  if (exp.inventory_retail_unit_price && Number.isFinite(Number(exp.inventory_retail_unit_price))) {
    return exp.inventory_retail_unit_price;
  }
  if (exp.inventory_price_type === 'RETAIL' && exp.inventory_unit_price && Number.isFinite(Number(exp.inventory_unit_price))) {
    return exp.inventory_unit_price;
  }
  return null;
}

function resolveExpensePurchaseUnit(exp: VehicleDualPrintInput['expenses'][number]): string | null {
  if (exp.inventory_purchase_unit_price && Number.isFinite(Number(exp.inventory_purchase_unit_price))) {
    return exp.inventory_purchase_unit_price;
  }
  if (exp.inventory_price_type === 'PURCHASE' && exp.inventory_unit_price && Number.isFinite(Number(exp.inventory_unit_price))) {
    return exp.inventory_unit_price;
  }
  return null;
}

export function buildVehicleOfficePrintSpec(input: VehicleDualPrintInput): FormalDocumentSpec {
  const { vehicle, purchase, financialPosition, expenses, sale } = input;
  const fmtDate = input.formatDate ?? ((v: string) => v.slice(0, 10));
  const purchaseCost = financialPosition?.purchase_cost ?? purchase?.purchase_cost ?? null;
  const investorName = financialPosition?.investor_responsibility?.investor_name ?? (purchase?.investor_id ? 'Linked Investor' : 'Company / Running Capital');
  const investorShare = financialPosition?.investor_share_percentage_snapshot ?? purchase?.investor_share_percentage_snapshot ?? null;
  const salePrice = sale?.sale_price ?? financialPosition?.sale_price ?? null;
  const profitLoss = financialPosition?.calculated_result
    ?? (salePrice !== null && financialPosition?.total_vehicle_cost
      ? (Number(salePrice) - Number(financialPosition.total_vehicle_cost)).toFixed(2)
      : null);

  const sections: FormalPrintSection[] = [
    {
      title: 'Vehicle Expenses (Purchase & Retail Pricing)',
      columns: [
        { key: 'date', label: 'Date', align: 'center', format: 'text' },
        { key: 'description', label: 'Description / Part', align: 'left', format: 'text' },
        { key: 'purchase_cost', label: 'Purchase Cost', align: 'right', format: 'text' },
        { key: 'retail_price', label: 'Retail Price', align: 'right', format: 'text' },
        { key: 'fitting', label: 'Fitting', align: 'right', format: 'text' },
        { key: 'amount', label: 'Recorded', align: 'right', format: 'currency' },
        { key: 'paid', label: 'Paid', align: 'right', format: 'currency' },
      ],
      rows: expenses
        .filter((exp) => !exp.is_reversed)
        .map((exp) => {
          const isInv = Boolean(exp.inventory_product_id || exp.inventory_product_name);
          const qty = Number(exp.inventory_quantity ?? '1');
          const pUnit = isInv ? resolveExpensePurchaseUnit(exp) : null;
          const rUnit = isInv ? resolveExpenseRetailUnit(exp) : null;
          const pTotal =
            isInv && exp.inventory_price_type === 'PURCHASE' && exp.amount && Number.isFinite(Number(exp.amount))
              ? Math.max(0, Number(exp.amount) - Number(exp.fitting_charge ?? '0')).toFixed(2)
              : pUnit !== null && Number.isFinite(qty)
              ? (Number(pUnit) * qty).toFixed(2)
              : null;
          const rTotal = rUnit !== null && Number.isFinite(qty) ? (Number(rUnit) * qty).toFixed(2) : null;
          return {
            date: fmtDate(exp.effective_at),
            description: isInv
              ? `${exp.inventory_product_name || exp.description} × ${exp.inventory_quantity ?? '1'}`
              : (exp.description || 'Expense'),
            purchase_cost: pTotal !== null ? formatFormalINR(pTotal) : '—',
            retail_price: rTotal !== null ? formatFormalINR(rTotal) : '—',
            fitting: isInv ? formatFormalINR(exp.fitting_charge ?? '0.00') : '—',
            amount: exp.amount,
            paid: exp.net_paid,
          };
        }),
    },
  ];

  if (sale) {
    sections.push({
      title: 'Sale & Buyer Receipts',
      columns: [
        { key: 'item', label: 'Particulars', align: 'left', format: 'text' },
        { key: 'amount', label: 'Amount', align: 'right', format: 'currency' },
      ],
      rows: [
        { item: `Vehicle Sale (${sale.buyer_name} · ${sale.buyer_phone})`, amount: sale.sale_price },
        { item: 'Net Buyer Receipts', amount: sale.net_received },
        { item: 'Receivable Balance', amount: sale.receivable },
      ],
    });
  }

  return {
    companyName: input.companyName ?? 'VIRMS',
    branchName: vehicle.branch_name,
    title: 'Vehicle Cost & Financial Position (Office / Internal Copy)',
    subtitle: `${vehicle.model} · ${vehicle.registration}`,
    documentCode: `OFF-${vehicle.id.slice(0, 8).toUpperCase()}`,
    orientation: 'landscape',
    metadata: [
      { label: 'Registration', value: vehicle.registration },
      { label: 'Model', value: vehicle.model },
      { label: 'Branch', value: vehicle.branch_name },
      { label: 'Status', value: vehicle.is_sold ? 'Sold' : 'Active Stock' },
      { label: 'Purchase Cost', value: purchaseCost ? formatFormalINR(purchaseCost) : '—' },
      { label: 'Investor', value: investorShare ? `${investorName} (${investorShare}%)` : investorName },
      { label: 'Investor Fund', value: formatFormalINR(financialPosition?.investor_fund_cost ?? purchase?.investor_fund_amount ?? '0.00') },
      { label: 'Running Capital', value: formatFormalINR(financialPosition?.running_capital_cost ?? purchase?.running_capital_amount ?? '0.00') },
    ],
    kpis: [
      { label: 'Purchase Cost', value: purchaseCost ? formatFormalINR(purchaseCost) : '—' },
      { label: 'Total Cost', value: financialPosition ? formatFormalINR(financialPosition.total_vehicle_cost) : '—' },
      { label: 'Sale Price', value: salePrice ? formatFormalINR(salePrice) : 'Unsold' },
      { label: 'Profit / Loss', value: profitLoss !== null ? formatFormalINR(profitLoss) : '—' },
      { label: 'Receipts', value: formatFormalINR(sale?.net_received ?? financialPosition?.actual_net_collection ?? '0.00') },
      { label: 'Receivable', value: sale ? formatFormalINR(sale.receivable) : (financialPosition?.buyer_receivable ? formatFormalINR(financialPosition.buyer_receivable) : '—') },
    ],
    sections,
    notes: ['INTERNAL DOCUMENT — Office copy containing vehicle purchase cost, investor funding, and product purchase costs. Do not share with customer or buyer.'],
    signatures: ['Prepared By', 'Accountant', 'Authorized Signatory'],
  };
}

export function buildVehicleCustomerPrintSpec(input: VehicleDualPrintInput): FormalDocumentSpec {
  const { vehicle, expenses, sale } = input;
  const fmtDate = input.formatDate ?? ((v: string) => v.slice(0, 10));

  const fittedProducts = expenses.filter(
    (exp) => !exp.is_reversed && Boolean(exp.inventory_product_id || exp.inventory_product_name),
  );

  let fittedRetailSum = 0;
  let hasAllRetail = fittedProducts.length > 0;
  const productRows = fittedProducts.map((exp) => {
    const qty = Number(exp.inventory_quantity ?? '1');
    const retailUnit = resolveExpenseRetailUnit(exp);
    const fitting = Number(exp.fitting_charge ?? '0');
    const lineTotal = retailUnit !== null && Number.isFinite(qty)
      ? Number(retailUnit) * qty + (Number.isFinite(fitting) ? fitting : 0)
      : null;
    if (lineTotal !== null) {
      fittedRetailSum += lineTotal;
    } else {
      hasAllRetail = false;
    }
    return {
      date: fmtDate(exp.effective_at),
      product: exp.inventory_product_name || exp.description || 'Accessory / Part',
      qty: exp.inventory_quantity ?? '1',
      retail_unit: retailUnit !== null ? formatFormalINR(retailUnit) : '—',
      fitting: formatFormalINR(exp.fitting_charge ?? '0.00'),
      total: lineTotal !== null ? formatFormalINR(lineTotal.toFixed(2)) : '—',
    };
  });

  const sections: FormalPrintSection[] = [];
  if (productRows.length > 0) {
    sections.push({
      title: 'Fitted Accessories & Parts (Retail)',
      columns: [
        { key: 'date', label: 'Date', align: 'center', format: 'text' },
        { key: 'product', label: 'Product', align: 'left', format: 'text' },
        { key: 'qty', label: 'Qty', align: 'right', format: 'text' },
        { key: 'retail_unit', label: 'Retail Price', align: 'right', format: 'text' },
        { key: 'fitting', label: 'Fitting', align: 'right', format: 'text' },
        { key: 'total', label: 'Total', align: 'right', format: 'text' },
      ],
      rows: productRows,
      totals: hasAllRetail
        ? { date: '', product: 'Fitted Products Total', qty: '', retail_unit: '', fitting: '', total: formatFormalINR(fittedRetailSum.toFixed(2)) }
        : null,
    });
  }

  if (sale) {
    sections.push({
      title: 'Sale & Payment Summary',
      columns: [
        { key: 'item', label: 'Particulars', align: 'left', format: 'text' },
        { key: 'amount', label: 'Amount', align: 'right', format: 'currency' },
      ],
      rows: [
        { item: `Vehicle Sale (${vehicle.registration})`, amount: sale.sale_price },
        { item: 'Buyer Receipts Received', amount: sale.net_received },
        { item: 'Receivable Balance', amount: sale.receivable },
      ],
    });
    if (sale.receipts && sale.receipts.length > 0) {
      sections.push({
        title: 'Buyer Receipts',
        columns: [
          { key: 'date', label: 'Date', align: 'center', format: 'text' },
          { key: 'reference', label: 'Reference', align: 'left', format: 'text' },
          { key: 'amount', label: 'Amount', align: 'right', format: 'currency' },
        ],
        rows: sale.receipts.map((rec) => ({
          date: fmtDate(rec.effective_at),
          reference: rec.reference || 'Receipt',
          amount: rec.amount,
        })),
      });
    }
  } else if (sections.length === 0) {
    sections.push({
      title: 'Vehicle Summary',
      columns: [
        { key: 'field', label: 'Detail', align: 'left', format: 'text' },
        { key: 'value', label: 'Value', align: 'left', format: 'text' },
      ],
      rows: [
        { field: 'Registration', value: vehicle.registration },
        { field: 'Model', value: vehicle.model },
        { field: 'Branch', value: vehicle.branch_name },
        { field: 'Status', value: 'Available' },
      ],
    });
  }

  const metadata: Array<{ label: string; value: string }> = [
    { label: 'Registration', value: vehicle.registration },
    { label: 'Model', value: vehicle.model },
    { label: 'Branch', value: vehicle.branch_name },
    { label: 'Status', value: sale ? 'Sold' : 'Available' },
  ];
  if (sale) {
    metadata.push(
      { label: 'Buyer Name', value: sale.buyer_name },
      { label: 'Buyer Phone', value: sale.buyer_phone || '—' },
      { label: 'Sold Date', value: fmtDate(sale.sold_at) },
    );
  }

  const kpis: Array<{ label: string; value: string }> = sale
    ? [
        { label: 'Vehicle Sale Price', value: formatFormalINR(sale.sale_price) },
        { label: 'Buyer Receipts', value: formatFormalINR(sale.net_received) },
        { label: 'Receivable Balance', value: formatFormalINR(sale.receivable) },
      ]
    : [];
  if (productRows.length > 0 && hasAllRetail) {
    kpis.push({ label: 'Fitted Parts (Retail)', value: formatFormalINR(fittedRetailSum.toFixed(2)) });
  }

  return {
    companyName: input.companyName ?? 'VIRMS',
    branchName: sale?.branch_name ?? vehicle.branch_name,
    title: sale ? 'Vehicle Sale & Accessories Statement (Customer Copy)' : 'Vehicle Accessories Statement (Customer Copy)',
    subtitle: `${vehicle.model} · ${vehicle.registration}`,
    documentCode: sale ? `CUST-${sale.id.slice(0, 8).toUpperCase()}` : `CUST-${vehicle.id.slice(0, 8).toUpperCase()}`,
    orientation: 'landscape',
    metadata,
    kpis,
    sections,
    signatures: sale ? ['Prepared By', 'Buyer Signature'] : ['Prepared By', 'Authorized Signatory'],
  };
}

export function buildSellerPurchaseReceiptSpec(input: {
  companyName?: string;
  vehicle: Phase5Vehicle;
  purchase: Phase5Purchase;
  formatDate?: (value: string) => string;
}): FormalDocumentSpec {
  const { vehicle, purchase } = input;
  const fmtDate = input.formatDate ?? ((v: string) => v.slice(0, 10));
  const payments = purchase.payments ?? [];

  const sections: FormalPrintSection[] = [
    {
      title: 'Seller Payment Installments',
      columns: [
        { key: 'idx', label: '#', align: 'center', format: 'text' },
        { key: 'date', label: 'Date', align: 'center', format: 'text' },
        { key: 'reference', label: 'Reference', align: 'left', format: 'text' },
        { key: 'kind', label: 'Type', align: 'center', format: 'text' },
        { key: 'amount', label: 'Amount', align: 'right', format: 'currency' },
      ],
      rows: payments.length > 0
        ? payments.map((p, idx) => ({
            idx: String(idx + 1),
            date: fmtDate(p.effective_at),
            reference: p.reference || 'Seller payment',
            kind: p.payment_kind ?? 'BALANCE',
            amount: p.amount,
          }))
        : [{ idx: '—', date: '—', reference: 'No seller payments recorded yet', kind: '—', amount: '0.00' }],
      totals: payments.length > 0
        ? { idx: '', date: '', reference: 'Total Paid to Seller', kind: '', amount: formatFormalINR(purchase.seller_paid) }
        : null,
    },
  ];

  return {
    companyName: input.companyName ?? 'VIRMS',
    branchName: vehicle.branch_name,
    title: 'Seller Purchase Payment Receipt',
    subtitle: `${vehicle.model} · ${vehicle.registration} · Seller: ${purchase.seller_name}`,
    documentCode: `SPAY-${purchase.id.slice(0, 8).toUpperCase()}`,
    orientation: 'landscape',
    metadata: [
      { label: 'Registration', value: vehicle.registration },
      { label: 'Model', value: vehicle.model },
      { label: 'Seller Name', value: purchase.seller_name },
      { label: 'Seller Phone', value: purchase.seller_phone || '—' },
      { label: 'Purchase Date', value: fmtDate(purchase.purchased_at) },
    ],
    kpis: [
      { label: 'Purchase Cost', value: formatFormalINR(purchase.purchase_cost) },
      { label: 'Paid So Far', value: formatFormalINR(purchase.seller_paid) },
      { label: 'Remaining Due', value: formatFormalINR(purchase.seller_payable) },
      { label: 'Investor Fund', value: formatFormalINR(purchase.investor_fund_amount) },
    ],
    sections,
    signatures: ['Prepared By', 'Seller Signature'],
  };
}
