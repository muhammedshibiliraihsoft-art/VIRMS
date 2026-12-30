import type { GarageCharge, GarageCustomerCost, GaragePrintData, GarageReceipt } from '../api/garageApi';

/** Printing is presentation only. Nothing here may create or change a financial record. */
export type GaragePrintLayout = 'A5' | 'A4' | '80mm' | '58mm';
export type GaragePrintDocument = 'charge' | 'receipt' | 'cost';
export type GaragePrintCopy = 'customer' | 'office';

export const PRINT_COPIES: { id: GaragePrintCopy; label: string }[] = [
  { id: 'customer', label: 'Customer Copy' },
  { id: 'office', label: 'Office / Internal Copy' },
];

export const PRINT_LAYOUTS: { id: GaragePrintLayout; label: string; description: string }[] = [
  { id: 'A5', label: 'A5 sheet', description: '210 × 148 mm landscape bill' },
  { id: 'A4', label: 'A4 landscape', description: '297 × 210 mm landscape bill' },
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

function header(
  data: GaragePrintData,
  document: GaragePrintDocument,
  copy?: GaragePrintCopy,
  branchHeader?: string | null,
): string {
  const title = copy === 'office'
    ? 'INTERNAL OFFICE COPY'
    : copy === 'customer'
      ? 'CUSTOMER BILL'
      : DOCUMENT_TITLES[document];
  const effectiveBranch = branchHeader === undefined ? data.branch_name : (branchHeader || '');
  return [
    '<header class="gp-header">',
    `<p class="gp-company">${escapeHtml(data.company_name)}</p>`,
    ...(effectiveBranch ? [`<p class="gp-branch">${escapeHtml(effectiveBranch)}</p>`] : []),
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

const ONES = ['', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen'];
const TENS = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety'];

function twoDigitsToWords(n: number): string {
  if (n < 20) return ONES[n];
  return `${TENS[Math.floor(n / 10)]}${n % 10 ? ` ${ONES[n % 10]}` : ''}`;
}

function threeDigitsToWords(n: number): string {
  const h = Math.floor(n / 100);
  const rest = n % 100;
  return `${h ? `${ONES[h]} Hundred` : ''}${h && rest ? ' ' : ''}${rest ? twoDigitsToWords(rest) : ''}`;
}

export function amountInWords(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const num = Number(value);
  if (!Number.isFinite(num)) return '—';
  const abs = Math.abs(num);
  let whole = Math.floor(abs);
  const paise = Math.round((abs - whole) * 100);
  if (whole === 0 && paise === 0) return 'Zero Only';
  const parts: string[] = [];
  if (whole >= 10000000) {
    parts.push(`${threeDigitsToWords(Math.floor(whole / 10000000))} Crore`);
    whole %= 10000000;
  }
  if (whole >= 100000) {
    parts.push(`${twoDigitsToWords(Math.floor(whole / 100000))} Lakh`);
    whole %= 100000;
  }
  if (whole >= 1000) {
    parts.push(`${twoDigitsToWords(Math.floor(whole / 1000))} Thousand`);
    whole %= 1000;
  }
  if (whole > 0) parts.push(threeDigitsToWords(whole));
  const prefix = num < 0 ? 'Minus ' : '';
  const rupeesPart = parts.length > 0 ? parts.join(' ') : 'Zero';
  const paisePart = paise > 0 ? ` and ${twoDigitsToWords(paise)} Paise` : '';
  return `${prefix}${rupeesPart}${paisePart} Only`;
}

function receiptLogoUrl(): string {
  if (typeof window !== 'undefined' && window.location?.origin) {
    return `${window.location.origin}/receipt-jeep.png`;
  }
  return '/receipt-jeep.png';
}

export const DEFAULT_BRANCH_ADDRESS = 'NEAR NENMINI VILLAGE OFFICE';
export const DEFAULT_BRANCH_PHONE = 'MOBILE : 9544725719';

const PAGE_RULES: Record<GaragePrintLayout, { page: string; sheet: string; body: string }> = {
  A5: { page: 'size: A5 landscape; margin: 5mm;', sheet: 'width: 198mm; min-height: 136mm;', body: 'font-size: 9pt;' },
  A4: { page: 'size: A4 landscape; margin: 8mm;', sheet: 'width: 279mm; min-height: 192mm;', body: 'font-size: 10pt;' },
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
    /* Landscape Boxed Sheet (A5 / A4) — Outfit Minimal */
    '.gs-sheet { display: flex; flex-direction: column; border: 0.9pt solid #27272a; background: #fff; color: #000; margin: 0 auto; width: calc(100% - 1pt); }',
    '.gs-internal-banner { background: transparent; color: #27272a; border-bottom: 0.5pt solid #d4d4d8; font-size: 0.72em; font-weight: 600; letter-spacing: 0.08em; text-align: center; padding: 1.2mm 3mm; text-transform: uppercase; }',
    '.gs-header { position: relative; display: flex; align-items: center; justify-content: center; min-height: 26mm; padding: 2.5mm 6mm 2mm; border-bottom: 0.75pt solid #27272a; background: transparent; }',
    '.gs-logo-wrap { position: absolute; left: 5mm; top: 50%; transform: translateY(-50%); display: flex; align-items: center; justify-content: flex-start; }',
    '.gs-logo { max-height: 24mm; max-width: 42mm; object-fit: contain; filter: contrast(1.04); }',
    '.gp-layout-A4 .gs-logo { max-height: 36mm; max-width: 60mm; }',
    '.gs-company-info { text-align: center; width: 100%; padding: 0 46mm; }',
    '.gs-company-name { margin: 0; font-size: 2.15em; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase; line-height: 1.08; color: #09090b; }',
    '.gs-company-branch { margin: 0.8mm 0 0; font-size: 0.96em; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; color: #18181b; }',
    '.gs-company-addr { margin: 1.2mm 0 0.6mm; font-size: 0.92em; font-weight: 500; letter-spacing: 0.05em; text-transform: uppercase; color: #3f3f46; }',
    '.gs-company-phone { margin: 0; font-size: 0.96em; font-weight: 600; letter-spacing: 0.04em; color: #09090b; }',
    '.gs-meta-bar { display: grid; grid-template-columns: 1fr 1.1fr 1fr; border-bottom: 0.75pt solid #27272a; font-size: 0.92em; }',
    '.gs-meta-cell { padding: 1.8mm 3mm; display: flex; align-items: center; gap: 2.5mm; min-width: 0; }',
    '.gs-meta-cell.gs-center { justify-content: center; font-weight: 600; font-size: 1.06em; letter-spacing: 0.07em; text-transform: uppercase; border-left: 0.5pt solid #a1a1aa; border-right: 0.5pt solid #a1a1aa; text-align: center; }',
    '.gs-meta-cell.gs-right { justify-content: space-between; gap: 3mm; }',
    '.gs-meta-label { font-weight: 500; color: #52525b; font-size: 0.72em; text-transform: uppercase; letter-spacing: 0.06em; }',
    '.gs-meta-value { font-weight: 700; color: #09090b; }',
    '.gs-table-wrap { flex: 1; min-height: 0; display: flex; flex-direction: column; }',
    '.gs-table { width: 100%; height: 100%; border-collapse: collapse; table-layout: fixed; }',
    '.gs-table thead th { border-bottom: 1.5px solid #000; border-right: 1px solid #d4d4d8; padding: 2.1mm 2.8mm; font-size: 0.84em; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; text-align: left; background: #fafafa; }',
    '.gs-table thead th:last-child { border-right: none; }',
    '.gs-table thead th.gs-num, .gs-table tbody td.gs-num, .gs-table tfoot td.gs-num { text-align: right; font-variant-numeric: tabular-nums; }',
    '.gs-table thead th.gs-c, .gs-table tbody td.gs-c { text-align: center; }',
    '.gs-table tbody td { border-right: 1px solid #e4e4e7; border-bottom: 1px solid #f4f4f5; padding: 1.9mm 2.8mm; font-size: 0.98em; font-weight: 400; vertical-align: middle; word-break: break-word; }',
    '.gs-table tbody td:last-child { border-right: none; }',
    '.gs-table tbody tr.gs-spacer td { height: 100%; min-height: 6mm; border-bottom: none; padding: 0; }',
    '.gs-table tfoot td { border-top: 1.5px solid #000; border-right: 1px solid #d4d4d8; padding: 2.1mm 2.8mm; font-weight: 700; font-size: 0.98em; font-variant-numeric: tabular-nums; }',
    '.gs-table tfoot td:last-child { border-right: none; }',
    '.gs-bottom-grid { display: grid; grid-template-columns: 1.32fr 1fr; border-top: 1.5px solid #000; background: #fff; }',
    '.gs-words-box { padding: 3mm 4.5mm; border-right: 1px solid #d4d4d8; display: flex; flex-direction: column; justify-content: center; gap: 2.5mm; }',
    '.gs-words-label { font-size: 0.68em; font-weight: 600; text-transform: uppercase; letter-spacing: 0.09em; color: #71717a; margin-bottom: 0.6mm; }',
    '.gs-words-text { font-size: 1.08em; font-weight: 600; color: #09090b; }',
    '.gs-work-inline { border-top: 1px solid #e4e4e7; padding-top: 2mm; }',
    '.gs-work-row { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6mm; font-size: 0.85em; color: #52525b; }',
    '.gs-work-row strong { font-size: 1.15em; font-weight: 700; color: #09090b; margin-right: 1mm; font-variant-numeric: tabular-nums; }',
    '.gs-note { font-size: 0.78em; color: #52525b; margin: 0; }',
    '.gs-totals-box { padding: 3mm 4.5mm; display: flex; flex-direction: column; justify-content: center; gap: 1.2mm; }',
    '.gs-tot-row { display: flex; justify-content: space-between; align-items: baseline; font-size: 0.92em; color: #3f3f46; font-variant-numeric: tabular-nums; }',
    '.gs-tot-row span:last-child { font-weight: 600; color: #09090b; }',
    '.gs-tot-row.gs-strong { font-weight: 700; font-size: 1.08em; color: #09090b; border-top: 1px solid #09090b; border-bottom: 1px solid #09090b; padding: 1.2mm 0; margin: 0.6mm 0; }',
    '.gs-tot-row.gs-strong span:last-child { font-weight: 800; }',
    '.gs-sig-row { display: grid; grid-template-columns: 1fr 1fr; border-top: 1px solid #d4d4d8; min-height: 14mm; background: #fff; }',
    '.gs-sig-cell { padding: 3mm 5mm 2mm; display: flex; flex-direction: column; justify-content: flex-end; font-size: 0.84em; }',
    '.gs-sig-cell.gs-left { border-right: 1px solid #e4e4e7; font-weight: 500; color: #3f3f46; }',
    '.gs-sig-cell.gs-right { align-items: flex-end; text-align: right; font-weight: 700; color: #09090b; }',
    '.gs-sig-line { border-top: 1px solid #a1a1aa; margin-bottom: 1mm; width: 48mm; }',
    '.gs-sig-cell.gs-right .gs-sig-line { margin-left: auto; }',
    '.gs-sig-auth { font-weight: 400; font-size: 0.88em; color: #52525b; }',
    '@media print { .gp-sheet, .gs-sheet { break-inside: avoid; } }',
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

function sheetHeader(
  data: GaragePrintData,
  docTitle: string,
  isOffice: boolean,
  branchHeader?: string | null,
): string {
  const charge = activeCharge(data);
  const invNo = charge?.reference || `#${data.id.slice(0, 8).toUpperCase()}`;
  const address = data.branch_address || DEFAULT_BRANCH_ADDRESS;
  const phone = data.branch_phone || DEFAULT_BRANCH_PHONE;
  const effectiveBranch = branchHeader === undefined ? '' : (branchHeader || '');
  const buyerLabel = isOffice ? 'Vehicle / Customer' : 'Buyer';
  const buyerValue = data.contact_phone
    ? `${data.vehicle_registration} · ${data.contact_name} · ${data.contact_phone}`
    : `${data.vehicle_registration} · ${data.contact_name}`;
  return [
    ...(isOffice ? ['<div class="gs-internal-banner">INTERNAL DOCUMENT — INTERNAL OFFICE COPY · DO NOT HAND TO CUSTOMER · INCLUDES WHOLESALE COST, PROFIT &amp; WORKER SUMMARY</div>'] : []),
    '<header class="gs-header">',
    `<div class="gs-logo-wrap"><img class="gs-logo" src="${escapeHtml(receiptLogoUrl())}" alt="${escapeHtml(data.company_name)}" /></div>`,
    '<div class="gs-company-info">',
    `<h1 class="gs-company-name">${escapeHtml(data.company_name)}</h1>`,
    ...(effectiveBranch ? [`<p class="gs-company-branch">${escapeHtml(effectiveBranch)}</p>`] : []),
    `<p class="gs-company-addr">${escapeHtml(address)}</p>`,
    `<p class="gs-company-phone">${escapeHtml(phone)}</p>`,
    '</div>',
    '</header>',
    '<div class="gs-meta-bar">',
    `<div class="gs-meta-cell"><span class="gs-meta-label">${escapeHtml(buyerLabel)}</span><span class="gs-meta-value">${escapeHtml(buyerValue)}</span></div>`,
    `<div class="gs-meta-cell gs-center">${escapeHtml(docTitle)}</div>`,
    '<div class="gs-meta-cell gs-right">',
    `<div><div class="gs-meta-label">Invoice No</div><div class="gs-meta-value">${escapeHtml(invNo)}</div></div>`,
    `<div><div class="gs-meta-label">Date</div><div class="gs-meta-value">${escapeHtml(formatDateTime(data.created_at).split(' ')[0])}</div></div>`,
    '</div>',
    '</div>',
  ].join('');
}

function customerSheetBody(data: GaragePrintData): string {
  const charge = activeCharge(data);
  const status = billStatus(data.customer_charge, data.outstanding);
  const activeCosts = data.costs.filter(cost => !cost.is_cancelled);
  const lineItems: Array<{ desc: string; qty: number; rate: string; discount: string; total: string; totalCents: number }> = [];
  for (const cost of activeCosts) {
    const isInv = Boolean(cost.inventory_product_id || cost.inventory_product_name);
    if (isInv || resolveRetailUnitPrice(cost) !== null) {
      const retailUnit = resolveRetailUnitPrice(cost);
      const qtyNum = Number(cost.inventory_quantity ?? '1');
      const safeQty = Number.isFinite(qtyNum) ? qtyNum : 1;
      const fittingCents = cents(cost.fitting_charge ?? '0.00');
      const partCents = retailUnit !== null
        ? Math.round(Number(retailUnit) * safeQty * 100)
        : 0;
      lineItems.push({
        desc: cost.inventory_product_name || cost.description || 'Part / Expense',
        qty: safeQty,
        rate: retailUnit !== null ? formatMoney(retailUnit) : '—',
        discount: '0.00',
        total: retailUnit !== null ? formatMoney(fromCents(partCents)) : '—',
        totalCents: partCents,
      });
      if (fittingCents > 0) {
        lineItems.push({
          desc: `${cost.inventory_product_name || cost.description || 'Part'} Fitting`,
          qty: 1,
          rate: formatMoney(fromCents(fittingCents)),
          discount: '0.00',
          total: formatMoney(fromCents(fittingCents)),
          totalCents: fittingCents,
        });
      }
    } else {
      const expCents = cents(cost.amount);
      lineItems.push({
        desc: cost.description || cost.reference || 'Service / Expense',
        qty: 1,
        rate: formatMoney(cost.amount),
        discount: '0.00',
        total: formatMoney(cost.amount),
        totalCents: expCents,
      });
    }
  }
  const itemsSumCents = lineItems.reduce((sum, item) => sum + item.totalCents, 0);
  if (charge && (lineItems.length === 0 || cents(charge.amount) !== itemsSumCents)) {
    lineItems.push({
      desc: charge.reason || charge.reference || 'Service Charge',
      qty: 1,
      rate: formatMoney(charge.amount),
      discount: '0.00',
      total: formatMoney(charge.amount),
      totalCents: cents(charge.amount),
    });
  }
  const retailSumCents = lineItems.reduce((sum, item) => sum + item.totalCents, 0);
  const displayTotal = data.customer_charge !== null ? data.customer_charge : (lineItems.length > 0 ? fromCents(retailSumCents) : null);
  const discountCents = cents(data.customer_charge_discount ?? '0.00');
  const discountStr = fromCents(discountCents);
  const grossStr = displayTotal !== null ? fromCents(cents(displayTotal) + discountCents) : null;
  const totalQty = lineItems.reduce((sum, item) => sum + item.qty, 0);
  const rowsHtml = lineItems.length === 0
    ? '<tr><td colspan="6" class="gs-c">No customer charge has been recorded.</td></tr>'
    : lineItems.map((item, idx) =>
        `<tr><td class="gs-c">${idx + 1}</td><td>${escapeHtml(item.desc)}</td><td class="gs-num">${escapeHtml(item.qty.toFixed(2))}</td><td class="gs-num">${escapeHtml(item.rate)}</td><td class="gs-num">${escapeHtml(item.discount)}</td><td class="gs-num">${escapeHtml(item.total)}</td></tr>`
      ).join('');
  const receipts = liveReceipts(data);
  const receiptsLine = receipts.length > 0
    ? `<p class="gs-note">Payments: ${receipts.map(row => `${escapeHtml(row.reference)} (${escapeHtml(formatMoney(row.amount))})`).join(' · ')}</p>`
    : '';
  return [
    '<div class="gs-table-wrap"><table class="gs-table">',
    '<colgroup><col style="width:6%" /><col style="width:48%" /><col style="width:10%" /><col style="width:12%" /><col style="width:10%" /><col style="width:14%" /></colgroup>',
    '<thead><tr><th class="gs-c">S/n</th><th>Description of Goods</th><th class="gs-num">Qty</th><th class="gs-num">Rate</th><th class="gs-num">Discount</th><th class="gs-num">Total</th></tr></thead>',
    `<tbody>${rowsHtml}<tr class="gs-spacer"><td></td><td></td><td></td><td></td><td></td><td></td></tr></tbody>`,
    `<tfoot><tr><td></td><td>Total (${escapeHtml(String(lineItems.length))} ${lineItems.length === 1 ? 'item' : 'items'})</td><td class="gs-num">${escapeHtml(totalQty.toFixed(2))}</td><td></td><td class="gs-num">${escapeHtml(formatMoney(discountStr))}</td><td class="gs-num">${escapeHtml(formatMoney(displayTotal))}</td></tr></tfoot>`,
    '</table></div>',
    '<div class="gs-bottom-grid">',
    '<div class="gs-words-box">',
    '<div><div class="gs-words-label">Amount in Words</div>',
    `<div class="gs-words-text">${escapeHtml(amountInWords(displayTotal))}</div></div>`,
    receiptsLine,
    `<p class="gs-note">${escapeHtml(status.tone === 'paid' ? 'Paid in full. Thank you for your business.' : 'Thank you for your business. Balance shown is payable to the garage.')}</p>`,
    `<p class="gp-badge gp-badge-${status.tone}" style="align-self:flex-start;">${escapeHtml(status.label)}</p>`,
    '</div>',
    '<div class="gs-totals-box">',
    ...(discountCents > 0 && grossStr !== null ? [`<div class="gs-tot-row"><span>Gross Amount</span><span>${escapeHtml(formatMoney(grossStr))}</span></div>`] : []),
    `<div class="gs-tot-row"><span>Discount</span><span>${escapeHtml(formatMoney(discountStr))}</span></div>`,
    `<div class="gs-tot-row"><span>Received Amt</span><span>${escapeHtml(formatMoney(data.received))}</span></div>`,
    `<div class="gs-tot-row gs-strong"><span>Net Amount</span><span>${escapeHtml(formatMoney(displayTotal))}</span></div>`,
    `<div class="gs-tot-row"><span>Balance Amt</span><span>${escapeHtml(formatMoney(data.outstanding))}</span></div>`,
    '</div></div>',
    '<div class="gs-sig-row">',
    '<div class="gs-sig-cell gs-left"><div class="gs-sig-line"></div><div>Customer\'s Seal &amp; Signature</div></div>',
    `<div class="gs-sig-cell gs-right"><div class="gs-sig-line"></div><div>${escapeHtml(data.company_name)}</div><div class="gs-sig-auth">Authorized Signatory</div></div>`,
    '</div>',
  ].join('');
}

function officeSheetBody(data: GaragePrintData): string {
  const activeCosts = data.costs.filter(cost => !cost.is_cancelled);
  const payable = activeCosts.reduce((total, cost) => total + cents(cost.payable), 0);
  const profitCents = data.customer_charge !== null ? cents(data.customer_charge) - cents(data.customer_cost_total) : null;
  let totalQty = 0;
  let totalPurchaseCents = 0;
  let totalRetailCents = 0;
  let totalFittingCents = 0;
  const rowsHtml = activeCosts.length === 0
    ? '<tr><td colspan="8" class="gs-c">No job cost has been recorded.</td></tr>'
    : activeCosts.map((cost: GarageCustomerCost, idx) => {
        const isInv = Boolean(cost.inventory_product_id || cost.inventory_product_name);
        const purchaseUnit = isInv ? resolvePurchaseUnitPrice(cost) : null;
        const retailUnit = isInv ? resolveRetailUnitPrice(cost) : null;
        const qtyNum = Number(cost.inventory_quantity ?? '1');
        if (Number.isFinite(qtyNum)) totalQty += qtyNum;
        const purchaseTotal = isInv && cost.inventory_price_type === 'PURCHASE' && cost.amount !== null && cost.amount !== undefined
          ? fromCents(Math.max(0, cents(cost.amount) - cents(cost.fitting_charge ?? '0.00')))
          : purchaseUnit !== null && Number.isFinite(qtyNum)
          ? fromCents(Math.round(Number(purchaseUnit) * qtyNum * 100))
          : (isInv ? null : cost.amount);
        const retailTotal = retailUnit !== null && Number.isFinite(qtyNum)
          ? fromCents(Math.round(Number(retailUnit) * qtyNum * 100))
          : null;
        const fitCents = isInv ? cents(cost.fitting_charge ?? '0.00') : 0;
        if (purchaseTotal !== null) totalPurchaseCents += cents(purchaseTotal);
        if (retailTotal !== null) totalRetailCents += cents(retailTotal);
        totalFittingCents += fitCents;
        const lineProfit = purchaseTotal !== null && retailTotal !== null
          ? formatMoney(fromCents(cents(retailTotal) + fitCents - cents(purchaseTotal)))
          : '—';
        const label = isInv
          ? `${cost.inventory_product_name || cost.description} × ${cost.inventory_quantity ?? '1'}`
          : (cost.description || cost.reference || 'Customer cost');
        return `<tr><td class="gs-c">${idx + 1}</td><td>${escapeHtml(label)}</td><td class="gs-num">${escapeHtml((Number.isFinite(qtyNum) ? qtyNum : 1).toFixed(2))}</td><td class="gs-num">${escapeHtml(purchaseTotal !== null ? formatMoney(purchaseTotal) : '—')}</td><td class="gs-num">${escapeHtml(retailTotal !== null ? formatMoney(retailTotal) : '—')}</td><td class="gs-num">${escapeHtml(isInv ? formatMoney(cost.fitting_charge ?? '0.00') : '—')}</td><td class="gs-num">${escapeHtml(lineProfit)}</td><td class="gs-num">${escapeHtml(`${formatMoney(cost.paid)} / ${formatMoney(cost.payable)}`)}</td></tr>`;
      }).join('');
  const workSummary = data.work_summary ?? null;
  const workHtml = workSummary
    ? `<div class="gs-work-inline"><div class="gs-words-label">Vehicle Work Summary (Internal Record)</div><div class="gs-work-row"><span><strong>${escapeHtml(String(workSummary.worker_count))}</strong>Workers</span><span><strong>${escapeHtml(String(workSummary.work_days))}</strong>Work Days</span><span><strong>${escapeHtml(String(workSummary.worker_days))}</strong>Worker-Days</span></div></div>`
    : '';
  return [
    '<div class="gs-table-wrap"><table class="gs-table">',
    '<colgroup><col style="width:5%" /><col style="width:31%" /><col style="width:7%" /><col style="width:11%" /><col style="width:11%" /><col style="width:10%" /><col style="width:11%" /><col style="width:14%" /></colgroup>',
    '<thead><tr><th class="gs-c">S/n</th><th>Cost / Part Description</th><th class="gs-num">Qty</th><th class="gs-num">Wholesale</th><th class="gs-num">Retail</th><th class="gs-num">Fitting</th><th class="gs-num">Profit</th><th class="gs-num">Paid / Due</th></tr></thead>',
    `<tbody>${rowsHtml}<tr class="gs-spacer"><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr></tbody>`,
    `<tfoot><tr><td></td><td>TOTAL</td><td class="gs-num">${escapeHtml(totalQty.toFixed(2))}</td><td class="gs-num">${escapeHtml(formatMoney(fromCents(totalPurchaseCents)))}</td><td class="gs-num">${escapeHtml(formatMoney(fromCents(totalRetailCents)))}</td><td class="gs-num">${escapeHtml(formatMoney(fromCents(totalFittingCents)))}</td><td class="gs-num">${escapeHtml(profitCents !== null ? formatMoney(fromCents(profitCents)) : '—')}</td><td class="gs-num">${escapeHtml(formatMoney(fromCents(payable)))}</td></tr></tfoot>`,
    '</table></div>',
    '<div class="gs-bottom-grid">',
    '<div class="gs-words-box">',
    workHtml,
    `<div><div class="gs-words-label">Amount in Words (Customer Charge)</div><div class="gs-words-text">${escapeHtml(amountInWords(data.customer_charge))}</div></div>`,
    '</div>',
    '<div class="gs-totals-box">',
    `<div class="gs-tot-row"><span>Total Wholesale Cost</span><span>${escapeHtml(formatMoney(data.customer_cost_total))}</span></div>`,
    `<div class="gs-tot-row"><span>Supplier Payable Due</span><span>${escapeHtml(formatMoney(fromCents(payable)))}</span></div>`,
    `<div class="gs-tot-row"><span>Customer Charge (Net)</span><span>${escapeHtml(formatMoney(data.customer_charge))}</span></div>`,
    ...(profitCents !== null ? [`<div class="gs-tot-row gs-strong"><span>Profit (Charge − Cost)</span><span>${escapeHtml(formatMoney(fromCents(profitCents)))}</span></div>`] : []),
    `<div class="gs-tot-row"><span>Received / Balance</span><span>${escapeHtml(`${formatMoney(data.received)} / ${formatMoney(data.outstanding)}`)}</span></div>`,
    '</div></div>',
    '<div class="gs-sig-row">',
    '<div class="gs-sig-cell gs-left"><div class="gs-sig-line"></div><div>Accountant Verification</div></div>',
    `<div class="gs-sig-cell gs-right"><div class="gs-sig-line"></div><div>${escapeHtml(data.company_name)}</div><div class="gs-sig-auth">Authorized Signatory (Office Copy)</div></div>`,
    '</div>',
  ].join('');
}

export function buildGarageDocument(
  data: GaragePrintData,
  document: GaragePrintDocument,
  options: {
    layout: GaragePrintLayout;
    receiptId?: string | null;
    copy?: GaragePrintCopy;
    branchHeader?: string | null;
  },
): string {
  const isSheet = options.layout === 'A5' || options.layout === 'A4';
  const docTitle = options.copy === 'office'
    ? 'OFFICE COPY'
    : options.copy === 'customer'
      ? 'CUSTOMER BILL'
      : DOCUMENT_TITLES[document];
  const fullTitle = options.copy === 'office' ? 'INTERNAL OFFICE COPY' : docTitle;
  const useCustomerSheet = isSheet && (options.copy === 'customer' || (options.copy === undefined && document === 'charge'));
  const useOfficeSheet = isSheet && options.copy === 'office';
  const contentHtml = useOfficeSheet || useCustomerSheet
    ? `<main class="gs-sheet" style="${PAGE_RULES[options.layout].sheet}">${sheetHeader(data, useOfficeSheet ? 'OFFICE COPY' : 'ESTIMATE BILL', useOfficeSheet, options.branchHeader)}${useOfficeSheet ? officeSheetBody(data) : customerSheetBody(data)}</main>`
    : (() => {
        const body = options.copy === 'office'
          ? officeCopyBody(data)
          : options.copy === 'customer'
            ? customerCopyBody(data)
            : document === 'charge' ? chargeBody(data) : document === 'receipt' ? receiptBody(data, options.receiptId ?? null) : costBody(data);
        return `<main class="gp-sheet">${header(data, document, options.copy, options.branchHeader)}${body}</main>`;
      })();
  return [
    '<!doctype html>',
    '<html lang="en">',
    '<head><meta charset="utf-8" />',
    `<title>${escapeHtml(fullTitle)} · ${escapeHtml(data.vehicle_registration)}</title>`,
    '<link rel="preconnect" href="https://fonts.googleapis.com" />',
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />',
    '<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Malayalam:wght@400;500;600;700&family=Outfit:wght@400;500;600;700;800&display=swap" rel="stylesheet" />',
    `<style>${layoutStyles(options.layout)}</style>`,
    '</head>',
    `<body class="gp-layout-${options.layout}">${contentHtml}</body>`,
    '</html>',
  ].join('');
}

/** Print a self-contained document through a hidden iframe so the app shell is never printed. */
export function printHtml(html: string): void {
  if (typeof document === 'undefined') throw new Error('Printing is not available in this environment.');
  if (typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('[data-garage-print-frame]').forEach((existing) => existing.remove());
  }
  const frame = document.createElement('iframe');
  frame.setAttribute('aria-hidden', 'true');
  frame.setAttribute('data-garage-print-frame', '');
  frame.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden;pointer-events:none;';
  document.body.appendChild(frame);
  const target = frame.contentDocument;
  if (!target) {
    frame.remove();
    throw new Error('Printing is not available in this environment.');
  }
  target.open();
  target.write(html);
  target.close();
  let printed = false;
  let cleaned = false;
  let fallbackTimer: ReturnType<typeof setTimeout> | null = null;
  const cleanup = () => {
    if (cleaned) return;
    cleaned = true;
    if (fallbackTimer !== null) {
      clearTimeout(fallbackTimer);
      fallbackTimer = null;
    }
    frame.remove();
  };
  const run = () => {
    if (printed) return;
    printed = true;
    const win = frame.contentWindow;
    if (win && typeof win.addEventListener === 'function') {
      win.addEventListener('afterprint', cleanup, { once: true });
    }
    // Keep the iframe mounted long enough for async Print Preview / Save-as-PDF dialogs
    // (Chrome Desktop, Chrome Android, Safari, Edge) instead of removing at 0ms.
    fallbackTimer = setTimeout(cleanup, 60_000);
    try {
      win?.focus();
      win?.print();
    } catch (err) {
      cleanup();
      throw err;
    }
  };
  if (target.readyState === 'complete') run();
  else frame.addEventListener('load', run, { once: true });
}
