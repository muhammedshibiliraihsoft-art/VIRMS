import type { GarageCharge, GarageCustomerCost, GaragePrintData, GarageReceipt } from '../api/garageApi';

/** Printing is presentation only. Nothing here may create or change a financial record. */
export type GaragePrintLayout = 'A5' | '80mm' | '58mm';
export type GaragePrintDocument = 'charge' | 'receipt' | 'cost';
export type GaragePrintCopy = 'customer' | 'office';

export const PRINT_COPIES: { id: GaragePrintCopy; label: string }[] = [
  { id: 'customer', label: 'Customer Copy' },
  { id: 'office', label: 'Office / Internal Copy' },
];

export const PRINT_LAYOUTS: { id: GaragePrintLayout; label: string; description: string }[] = [
  { id: 'A5', label: 'A5 sheet', description: '148 × 210 mm customer bill' },
  { id: '80mm', label: '80mm thermal', description: '80mm receipt printer' },
  { id: '58mm', label: '58mm thermal', description: '58mm receipt printer' },
];

export const PRINT_DOCUMENTS: { id: GaragePrintDocument; label: string; description: string }[] = [
  { id: 'charge', label: 'Customer Bill / Charge', description: 'Charge, payments received and balance due' },
  { id: 'receipt', label: 'Payment Receipt', description: 'One recorded receipt with the balance after it' },
  { id: 'cost', label: 'Job Cost Sheet (internal)', description: 'Recorded job costs and cost vouchers' },
];

const DOCUMENT_TITLES: Record<GaragePrintDocument, string> = {
  charge: 'CUSTOMER BILL',
  receipt: 'PAYMENT RECEIPT',
  cost: 'JOB COST SHEET',
};

const HTML_ESCAPES: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

export function escapeHtml(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, character => HTML_ESCAPES[character]);
}

export function formatMoney(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const amount = Number(value);
  if (!Number.isFinite(amount)) return '—';
  return `₹${amount.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const pad = (part: number) => String(part).padStart(2, '0');
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (dateOnly) return `${dateOnly[3]}-${dateOnly[2]}-${dateOnly[1]}`;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return `${pad(date.getDate())}-${pad(date.getMonth() + 1)}-${date.getFullYear()} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

const cents = (value: string | null | undefined): number => Math.round(Number(value ?? '0') * 100);
const fromCents = (value: number): string => (value / 100).toFixed(2);

export function billStatus(charge: string | null, outstanding: string | null): { label: string; tone: 'paid' | 'partial' | 'unpaid' | 'none' } {
  if (charge === null) return { label: 'NO BILL', tone: 'none' };
  const due = cents(outstanding);
  if (due <= 0) return { label: 'PAID', tone: 'paid' };
  return cents(charge) - due > 0 ? { label: 'PARTIAL', tone: 'partial' } : { label: 'UNPAID', tone: 'unpaid' };
}

const activeCharge = (data: GaragePrintData): GarageCharge | null => data.charges.length === 0 ? null : data.charges.reduce((latest, row) => (row.version > latest.version ? row : latest));

const liveReceipts = (data: GaragePrintData): GarageReceipt[] => data.receipts.filter(row => !row.is_void).slice().sort((left, right) => (left.effective_at === right.effective_at ? left.id.localeCompare(right.id) : left.effective_at.localeCompare(right.effective_at)));

export function selectReceipt(data: GaragePrintData, receiptId?: string | null): GarageReceipt | null {
  const receipts = liveReceipts(data);
  if (receipts.length === 0) return null;
  if (!receiptId) return receipts[receipts.length - 1];
  return receipts.find(row => row.id === receiptId) ?? null;
}

function metaRow(label: string, value: string): string {
  return `<div class="gp-meta-row"><span class="gp-meta-label">${escapeHtml(label)}</span><span class="gp-meta-value">${escapeHtml(value)}</span></div>`;
}

function header(data: GaragePrintData, document: GaragePrintDocument, copy?: GaragePrintCopy): string {
  const title = copy === 'office'
    ? 'INTERNAL OFFICE COPY'
    : copy === 'customer'
      ? 'CUSTOMER BILL'
      : DOCUMENT_TITLES[document];
  return [
    '<header class="gp-header">',
    `<p class="gp-company">${escapeHtml(data.company_name)}</p>`,
    `<p class="gp-branch">${escapeHtml(data.branch_name)}</p>`,
    `<p class="gp-doctype">${escapeHtml(title)}</p>`,
    '</header>',
  ].join('');
}

function jobMeta(data: GaragePrintData): string {
  return [
    '<section class="gp-meta">',
    metaRow('Job', `#${data.id.slice(0, 8).toUpperCase()}`),
    metaRow('Date', formatDateTime(data.created_at)),
    metaRow('Vehicle', `${data.vehicle_registration} · ${data.vehicle_model}`),
    metaRow('Customer', data.contact_phone ? `${data.contact_name} · ${data.contact_phone}` : data.contact_name),
    '</section>',
  ].join('');
}

function totalsRow(label: string, value: string, strong = false): string {
  return `<div class="gp-total-row${strong ? ' gp-total-strong' : ''}"><span>${escapeHtml(label)}</span><span>${escapeHtml(value)}</span></div>`;
}

function retailPartsSection(data: GaragePrintData): string {
  const inventoryCosts = data.costs.filter(
    cost => !cost.is_cancelled && Boolean(cost.inventory_product_id || cost.inventory_product_name),
  );
  if (inventoryCosts.length === 0) return '';
  return [
    '<section class="gp-items">',
    '<p class="gp-section-title">Parts &amp; Fitting (Retail)</p>',
    `<table class="gp-table"><thead><tr><th>Item</th><th class="gp-num">Qty</th><th class="gp-num">Retail</th><th class="gp-num">Fitting</th><th class="gp-num">Total</th></tr></thead><tbody>${inventoryCosts.map((cost) => {
      const retailUnit = resolveRetailUnitPrice(cost);
      const qtyNum = Number(cost.inventory_quantity ?? '1');
      const fittingCents = cents(cost.fitting_charge ?? '0.00');
      const lineTotal = retailUnit !== null && Number.isFinite(qtyNum)
        ? fromCents(Math.round(Number(retailUnit) * qtyNum * 100) + fittingCents)
        : null;
      return `<tr><td>${escapeHtml(cost.inventory_product_name || cost.description || 'Part')}</td><td class="gp-num">${escapeHtml(cost.inventory_quantity ?? '1')}</td><td class="gp-num">${escapeHtml(retailUnit !== null ? formatMoney(retailUnit) : '—')}</td><td class="gp-num">${escapeHtml(formatMoney(cost.fitting_charge ?? '0.00'))}</td><td class="gp-num">${escapeHtml(lineTotal !== null ? formatMoney(lineTotal) : '—')}</td></tr>`;
    }).join('')}</tbody></table>`,
    '</section>',
  ].join('');
}

function chargeBody(data: GaragePrintData): string {
  const charge = activeCharge(data);
  const status = billStatus(data.customer_charge, data.outstanding);
  const receipts = liveReceipts(data);
  const partsSection = retailPartsSection(data);
  const lines = charge
    ? `<div class="gp-line"><span class="gp-line-text">${escapeHtml(charge.reference || 'No voucher')}${charge.reason ? ` · ${escapeHtml(charge.reason)}` : ''}</span><span class="gp-line-amount">${escapeHtml(formatMoney(charge.amount))}</span></div>`
    : '<p class="gp-empty">No customer charge has been recorded.</p>';
  const payments = receipts.length === 0
    ? '<p class="gp-empty">No payment recorded.</p>'
    : `<ul class="gp-payments">${receipts.map(row => `<li><span>${escapeHtml(formatDateTime(row.effective_at))} · ${escapeHtml(row.reference)}${row.account_label ? ` · ${escapeHtml(row.account_label)}` : ''}</span><span>${escapeHtml(formatMoney(row.amount))}</span></li>`).join('')}</ul>`;
  return [
    jobMeta(data),
    partsSection,
    '<section class="gp-items">',
    '<p class="gp-section-title">Charge</p>',
    lines,
    '</section>',
    '<section class="gp-totals">',
    totalsRow('Total charge', formatMoney(data.customer_charge)),
    totalsRow('Total paid', formatMoney(data.received)),
    totalsRow('Balance due', formatMoney(data.outstanding), true),
    `<p class="gp-badge gp-badge-${status.tone}">${escapeHtml(status.label)}</p>`,
    '</section>',
    '<section class="gp-items">',
    '<p class="gp-section-title">Payments received</p>',
    payments,
    '</section>',
    footer(status.tone === 'paid' ? 'Paid in full. Thank you for your business.' : 'Balance shown is payable to the garage.'),
  ].join('');
}

function receiptBody(data: GaragePrintData, receiptId: string | null): string {
  const receipt = selectReceipt(data, receiptId);
  if (!receipt) return [jobMeta(data), '<p class="gp-empty">No payment receipt has been recorded for this job.</p>'].join('');
  const ordered = liveReceipts(data);
  const index = ordered.findIndex(row => row.id === receipt.id);
  const paidToDate = ordered.slice(0, index + 1).reduce((total, row) => total + cents(row.amount), 0);
  const chargeCents = cents(data.customer_charge);
  const balanceAfter = data.customer_charge === null ? null : fromCents(chargeCents - paidToDate);
  const status = billStatus(data.customer_charge, balanceAfter);
  return [
    jobMeta(data),
    '<section class="gp-items">',
    '<p class="gp-section-title">Receipt</p>',
    `<div class="gp-line"><span class="gp-line-text">Receipt reference</span><span class="gp-line-amount">${escapeHtml(receipt.reference)}</span></div>`,
    `<div class="gp-line"><span class="gp-line-text">Received on</span><span class="gp-line-amount">${escapeHtml(formatDateTime(receipt.effective_at))}</span></div>`,
    `<div class="gp-line"><span class="gp-line-text">Cash / Bank</span><span class="gp-line-amount">${escapeHtml(receipt.account_label || '—')}</span></div>`,
    '</section>',
    '<section class="gp-totals">',
    totalsRow('Amount received', formatMoney(receipt.amount), true),
    totalsRow('Total charge', formatMoney(data.customer_charge)),
    totalsRow('Paid up to this receipt', formatMoney(fromCents(paidToDate))),
    totalsRow('Balance after this receipt', balanceAfter === null ? '—' : formatMoney(balanceAfter)),
    `<p class="gp-badge gp-badge-${status.tone}">${escapeHtml(status.label)}</p>`,
    '</section>',
    footer('This receipt confirms money received. Keep it for your records.'),
  ].join('');
}

function costBody(data: GaragePrintData): string {
  const rows = data.costs.length === 0
    ? '<p class="gp-empty">No job cost has been recorded.</p>'
    : `<table class="gp-table"><thead><tr><th>Cost</th><th>Voucher</th><th class="gp-num">Amount</th><th class="gp-num">Due</th></tr></thead><tbody>${data.costs.map((cost: GarageCustomerCost) => `<tr><td>${escapeHtml(cost.description || cost.inventory_product_name || 'Customer cost')}</td><td>${escapeHtml(cost.reference || 'No voucher')}</td><td class="gp-num">${escapeHtml(formatMoney(cost.amount))}</td><td class="gp-num">${escapeHtml(formatMoney(cost.payable))}</td></tr>`).join('')}</tbody></table>`;
  const paid = data.costs.reduce((total, cost) => total + cents(cost.paid), 0);
  const refunded = data.costs.reduce((total, cost) => total + cents(cost.refunded), 0);
  const payable = data.costs.reduce((total, cost) => total + cents(cost.payable), 0);
  return [
    jobMeta(data),
    '<section class="gp-items">',
    '<p class="gp-section-title">Recorded job costs</p>',
    rows,
    '</section>',
    '<section class="gp-totals">',
    totalsRow('Total recorded cost', formatMoney(data.customer_cost_total), true),
    totalsRow('Paid to suppliers', formatMoney(fromCents(paid))),
    ...(refunded > 0 ? [totalsRow('Refunded by suppliers', formatMoney(fromCents(refunded)))] : []),
    totalsRow('Cost payable', formatMoney(fromCents(payable))),
    '</section>',
    '<p class="gp-internal">INTERNAL DOCUMENT — not a customer bill. Do not hand this sheet to the customer.</p>',
    footer('Internal cost record.'),
  ].join('');
}

function footer(note: string): string {
  return `<footer class="gp-footer"><p>${escapeHtml(note)}</p><p class="gp-signature">Authorized signatory</p></footer>`;
}

const PAGE_RULES: Record<GaragePrintLayout, { page: string; sheet: string; body: string }> = {
  A5: { page: 'size: 148mm 210mm; margin: 6mm;', sheet: 'width: 136mm;', body: 'font-size: 10.5pt;' },
  '80mm': { page: 'size: 80mm auto; margin: 2mm;', sheet: 'width: 76mm;', body: 'font-size: 11px;' },
  '58mm': { page: 'size: 58mm auto; margin: 1.5mm;', sheet: 'width: 55mm;', body: 'font-size: 10px;' },
};

function layoutStyles(layout: GaragePrintLayout): string {
  const rules = PAGE_RULES[layout];
  return [
    `@page { ${rules.page} }`,
    '* { -webkit-print-color-adjust: exact; print-color-adjust: exact; }',
    'html, body { margin: 0; padding: 0; background: #ffffff; color: #000000; }',
    'body { font-family: "Outfit", "Noto Sans Malayalam", system-ui, -apple-system, sans-serif; }',
    `body { ${rules.body} }`,
    `.gp-sheet { ${rules.sheet} margin: 0 auto; padding: 2mm 0; background: #ffffff; color: #000000; }`,
    '.gp-header { text-align: center; border-bottom: 1.5px solid #000000; padding-bottom: 1.5mm; margin-bottom: 1.5mm; }',
    '.gp-company { margin: 0; font-size: 1.35em; font-weight: 800; letter-spacing: 0.02em; text-transform: uppercase; }',
    '.gp-branch { margin: 0.5mm 0 0; font-size: 0.95em; font-weight: 600; }',
    '.gp-doctype { margin: 1mm 0 0; font-size: 0.85em; font-weight: 700; letter-spacing: 0.12em; }',
    '.gp-meta { display: flex; flex-direction: column; gap: 0.6mm; margin-bottom: 1.5mm; }',
    '.gp-meta-row { display: flex; justify-content: space-between; gap: 3mm; }',
    '.gp-meta-label { font-weight: 600; }',
    '.gp-meta-value { text-align: right; }',
    '.gp-section-title { margin: 0 0 0.8mm; font-size: 0.9em; font-weight: 800; text-transform: uppercase; letter-spacing: 0.08em; }',
    '.gp-items { margin-bottom: 1.5mm; }',
    '.gp-line { display: flex; justify-content: space-between; gap: 3mm; padding: 0.5mm 0; border-bottom: 1px solid #000000; }',
    '.gp-line-text { min-width: 0; word-break: break-word; }',
    '.gp-line-amount { white-space: nowrap; font-variant-numeric: tabular-nums; }',
    '.gp-table { width: 100%; border-collapse: collapse; border: 1px solid #000000; }',
    '.gp-table th, .gp-table td { padding: 0.6mm 0.8mm; border: 1px solid #000000; text-align: left; vertical-align: top; word-break: break-word; }',
    '.gp-table .gp-num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }',
    '.gp-totals { border-top: 1.5px solid #000000; border-bottom: 1.5px solid #000000; padding: 1mm 0; margin-bottom: 1.5mm; }',
    '.gp-total-row { display: flex; justify-content: space-between; gap: 3mm; padding: 0.4mm 0; }',
    '.gp-total-strong { font-weight: 800; font-size: 1.1em; }',
    '.gp-badge { display: inline-block; margin: 1mm 0 0; padding: 0.4mm 2mm; border: 1px solid #000000; border-radius: 1mm; font-weight: 700; letter-spacing: 0.08em; }',
    '.gp-payments { list-style: none; margin: 0; padding: 0; }',
    '.gp-payments li { display: flex; justify-content: space-between; gap: 3mm; padding: 0.5mm 0; border-bottom: 1px solid #000000; }',
    '.gp-empty { margin: 0; font-style: italic; }',
    '.gp-internal { font-weight: 700; text-align: center; margin: 0 0 1.5mm; }',
    '.gp-footer { text-align: center; margin-top: 2mm; }',
    '.gp-footer p { margin: 0.5mm 0; }',
    '.gp-signature { margin-top: 4mm; padding-top: 1mm; border-top: 1px solid #000000; display: inline-block; }',
    '@media print { .gp-sheet { break-inside: avoid; } }',
  ].join('\n');
}

function resolveRetailUnitPrice(cost: GarageCustomerCost): string | null {
  if (cost.inventory_retail_unit_price && Number.isFinite(Number(cost.inventory_retail_unit_price))) {
    return cost.inventory_retail_unit_price;
  }
  if (cost.inventory_price_type === 'RETAIL' && cost.inventory_unit_price && Number.isFinite(Number(cost.inventory_unit_price))) {
    return cost.inventory_unit_price;
  }
  return null;
}

function resolvePurchaseUnitPrice(cost: GarageCustomerCost): string | null {
  if (cost.inventory_purchase_unit_price && Number.isFinite(Number(cost.inventory_purchase_unit_price))) {
    return cost.inventory_purchase_unit_price;
  }
  if (cost.inventory_price_type === 'PURCHASE' && cost.inventory_unit_price && Number.isFinite(Number(cost.inventory_unit_price))) {
    return cost.inventory_unit_price;
  }
  return null;
}

function customerCopyBody(data: GaragePrintData): string {
  const charge = activeCharge(data);
  const status = billStatus(data.customer_charge, data.outstanding);
  const receipts = liveReceipts(data);
  const partsSection = retailPartsSection(data);
  const lines = charge
    ? `<div class="gp-line"><span class="gp-line-text">${escapeHtml(charge.reference || 'Service Charge')}${charge.reason ? ` · ${escapeHtml(charge.reason)}` : ''}</span><span class="gp-line-amount">${escapeHtml(formatMoney(charge.amount))}</span></div>`
    : '<p class="gp-empty">No customer charge has been recorded.</p>';
  const payments = receipts.length === 0
    ? '<p class="gp-empty">No payment recorded.</p>'
    : `<ul class="gp-payments">${receipts.map(row => `<li><span>${escapeHtml(formatDateTime(row.effective_at))} · ${escapeHtml(row.reference)}${row.account_label ? ` · ${escapeHtml(row.account_label)}` : ''}</span><span>${escapeHtml(formatMoney(row.amount))}</span></li>`).join('')}</ul>`;
  return [
    jobMeta(data),
    partsSection,
    '<section class="gp-items">',
    '<p class="gp-section-title">Service Charge</p>',
    lines,
    '</section>',
    '<section class="gp-totals">',
    totalsRow('Total charge', formatMoney(data.customer_charge)),
    totalsRow('Total paid', formatMoney(data.received)),
    totalsRow('Balance due', formatMoney(data.outstanding), true),
    `<p class="gp-badge gp-badge-${status.tone}">${escapeHtml(status.label)}</p>`,
    '</section>',
    '<section class="gp-items">',
    '<p class="gp-section-title">Payments received</p>',
    payments,
    '</section>',
    footer(status.tone === 'paid' ? 'Paid in full. Thank you for your business.' : 'Balance shown is payable to the garage.'),
  ].join('');
}

function officeCopyBody(data: GaragePrintData): string {
  const activeCosts = data.costs.filter(cost => !cost.is_cancelled);
  const receipts = liveReceipts(data);
  const rows = activeCosts.length === 0
    ? '<p class="gp-empty">No job cost has been recorded.</p>'
    : `<table class="gp-table"><thead><tr><th>Cost / Part</th><th class="gp-num">Purchase</th><th class="gp-num">Retail</th><th class="gp-num">Fitting</th><th class="gp-num">Paid / Due</th></tr></thead><tbody>${activeCosts.map((cost: GarageCustomerCost) => {
      const isInv = Boolean(cost.inventory_product_id || cost.inventory_product_name);
      const purchaseUnit = isInv ? resolvePurchaseUnitPrice(cost) : null;
      const retailUnit = isInv ? resolveRetailUnitPrice(cost) : null;
      const qtyNum = Number(cost.inventory_quantity ?? '1');
      const purchaseTotal = isInv && cost.inventory_price_type === 'PURCHASE' && cost.amount !== null && cost.amount !== undefined
        ? fromCents(Math.max(0, cents(cost.amount) - cents(cost.fitting_charge ?? '0.00')))
        : purchaseUnit !== null && Number.isFinite(qtyNum)
        ? fromCents(Math.round(Number(purchaseUnit) * qtyNum * 100))
        : (isInv ? '—' : cost.amount);
      const retailTotal = retailUnit !== null && Number.isFinite(qtyNum)
        ? fromCents(Math.round(Number(retailUnit) * qtyNum * 100))
        : '—';
      const label = isInv
        ? `${cost.inventory_product_name || cost.description} × ${cost.inventory_quantity ?? '1'}`
        : (cost.description || cost.reference || 'Customer cost');
      return `<tr><td>${escapeHtml(label)}</td><td class="gp-num">${escapeHtml(purchaseTotal === '—' ? '—' : formatMoney(purchaseTotal))}</td><td class="gp-num">${escapeHtml(retailTotal === '—' ? '—' : formatMoney(retailTotal))}</td><td class="gp-num">${escapeHtml(isInv ? formatMoney(cost.fitting_charge ?? '0.00') : '—')}</td><td class="gp-num">${escapeHtml(`${formatMoney(cost.paid)} / ${formatMoney(cost.payable)}`)}</td></tr>`;
    }).join('')}</tbody></table>`;
  const paid = activeCosts.reduce((total, cost) => total + cents(cost.paid), 0);
  const refunded = activeCosts.reduce((total, cost) => total + cents(cost.refunded), 0);
  const payable = activeCosts.reduce((total, cost) => total + cents(cost.payable), 0);
  const profitCents = data.customer_charge !== null ? cents(data.customer_charge) - cents(data.customer_cost_total) : null;
  const workSummary = data.work_summary ?? null;
  const workSection = workSummary
    ? [
        '<section class="gp-items">',
        '<p class="gp-section-title">Vehicle work summary</p>',
        '<table class="gp-table"><thead><tr><th>Distinct workers</th><th class="gp-num">Work days</th><th class="gp-num">Worker-days</th></tr></thead><tbody>',
        `<tr><td>${escapeHtml(String(workSummary.worker_count))}</td><td class="gp-num">${escapeHtml(String(workSummary.work_days))}</td><td class="gp-num">${escapeHtml(String(workSummary.worker_days))}</td></tr>`,
        '</tbody></table>',
        '</section>',
      ].join('')
    : '';
  const payments = receipts.length === 0
    ? '<p class="gp-empty">No payment recorded.</p>'
    : `<ul class="gp-payments">${receipts.map(row => `<li><span>${escapeHtml(formatDateTime(row.effective_at))} · ${escapeHtml(row.reference)}</span><span>${escapeHtml(formatMoney(row.amount))}</span></li>`).join('')}</ul>`;
  return [
    '<p class="gp-internal">INTERNAL DOCUMENT — Office copy with purchase costs and supplier payables. Do not hand to customer.</p>',
    jobMeta(data),
    '<section class="gp-items">',
    '<p class="gp-section-title">Recorded job costs (Purchase &amp; Retail)</p>',
    rows,
    '</section>',
    '<section class="gp-totals">',
    totalsRow('Total recorded cost', formatMoney(data.customer_cost_total), true),
    totalsRow('Paid to suppliers', formatMoney(fromCents(paid))),
    ...(refunded > 0 ? [totalsRow('Refunded by suppliers', formatMoney(fromCents(refunded)))] : []),
    totalsRow('Supplier payable due', formatMoney(fromCents(payable))),
    totalsRow('Customer charge', formatMoney(data.customer_charge)),
    ...(profitCents !== null ? [totalsRow('Profit (Charge − Cost)', formatMoney(fromCents(profitCents)), true)] : []),
    totalsRow('Customer payments received', formatMoney(data.received)),
    totalsRow('Customer balance due', formatMoney(data.outstanding), true),
    '</section>',
    workSection,
    '<section class="gp-items">',
    '<p class="gp-section-title">Customer receipts</p>',
    payments,
    '</section>',
    footer('Internal office record.'),
  ].join('');
}

export function buildGarageDocument(data: GaragePrintData, document: GaragePrintDocument, options: { layout: GaragePrintLayout; receiptId?: string | null; copy?: GaragePrintCopy }): string {
  const body = options.copy === 'office'
    ? officeCopyBody(data)
    : options.copy === 'customer'
      ? customerCopyBody(data)
      : document === 'charge' ? chargeBody(data) : document === 'receipt' ? receiptBody(data, options.receiptId ?? null) : costBody(data);
  const docTitle = options.copy === 'office'
    ? 'INTERNAL OFFICE COPY'
    : options.copy === 'customer'
      ? 'CUSTOMER BILL'
      : DOCUMENT_TITLES[document];
  return [
    '<!doctype html>',
    '<html lang="en">',
    '<head><meta charset="utf-8" />',
    `<title>${escapeHtml(docTitle)} · ${escapeHtml(data.vehicle_registration)}</title>`,
    '<link rel="preconnect" href="https://fonts.googleapis.com" />',
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />',
    '<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Malayalam:wght@400;500;600;700&family=Outfit:wght@400;500;600;700;800&display=swap" rel="stylesheet" />',
    `<style>${layoutStyles(options.layout)}</style>`,
    '</head>',
    `<body class="gp-layout-${options.layout}"><main class="gp-sheet">${header(data, document, options.copy)}${body}</main></body>`,
    '</html>',
  ].join('');
}

/** Print a self-contained document through a hidden iframe so the app shell is never printed. */
export function printHtml(html: string): void {
  if (typeof document === 'undefined') throw new Error('Printing is not available in this environment.');
  const frame = document.createElement('iframe');
  frame.setAttribute('aria-hidden', 'true');
  frame.setAttribute('data-garage-print-frame', '');
  frame.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0;';
  document.body.appendChild(frame);
  const target = frame.contentDocument;
  if (!target) {
    frame.remove();
    throw new Error('Printing is not available in this environment.');
  }
  target.open();
  target.write(html);
  target.close();
  const run = () => {
    try {
      frame.contentWindow?.focus();
      frame.contentWindow?.print();
    } finally {
      setTimeout(() => frame.remove(), 0);
    }
  };
  if (target.readyState === 'complete') run();
  else frame.addEventListener('load', run, { once: true });
}
