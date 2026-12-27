import { amountInWords, DEFAULT_BRANCH_ADDRESS, DEFAULT_BRANCH_PHONE, escapeHtml, printHtml } from './garagePrint';
import type { Phase5Purchase, Phase5Vehicle, VehicleConfirmedResult } from '../api/phase5Api';

export type FormalPrintOrientation = 'portrait' | 'landscape';
export type FormalPrintPaperSize = 'A5' | 'A4';
export type FormalPrintColorMode = 'color' | 'bw';

export interface FormalPrintColumn {
  key: string;
  label: string;
  align?: 'left' | 'center' | 'right';
  format?: 'text' | 'currency' | 'number';
  group?: string;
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
  branchAddress?: string;
  branchPhone?: string;
  investorName?: string;
  title: string;
  subtitle?: string;
  documentCode?: string;
  generatedAt?: string;
  orientation?: FormalPrintOrientation;
  layoutMode?: 'report' | 'invoice';
  partyLabel?: string;
  partyValue?: string;
  invoiceNoLabel?: string;
  invoiceDateLabel?: string;
  invoiceDateValue?: string;
  internalBanner?: string;
  amountInWordsLabel?: string;
  amountInWords?: string;
  summaryRows?: Array<{ label: string; value: string; emphasize?: boolean }>;
  workSummary?: { workerCount: number; workDays: number; workerDays: number } | null;
  leftFooterNote?: string;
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

function buildFormalTheadHtml(columns: FormalPrintColumn[]): string {
  const hasGroups = columns.some((c) => Boolean(c.group));
  if (!hasGroups) {
    return `<thead><tr>${columns
      .map(
        (c) =>
          `<th class="align-${c.align ?? 'left'}">${escapeHtml(c.label)}</th>`,
      )
      .join('')}</tr></thead>`;
  }
  const topCells: string[] = [];
  const subCells: string[] = [];
  for (let i = 0; i < columns.length; ) {
    const col = columns[i];
    if (!col.group) {
      topCells.push(
        `<th rowspan="2" class="align-${col.align ?? 'left'}">${escapeHtml(col.label)}</th>`,
      );
      i += 1;
      continue;
    }
    const groupName = col.group;
    let span = 0;
    while (i + span < columns.length && columns[i + span].group === groupName) {
      const sub = columns[i + span];
      subCells.push(
        `<th class="align-${sub.align ?? 'left'} sub-th">${escapeHtml(sub.label)}</th>`,
      );
      span += 1;
    }
    topCells.push(
      `<th colspan="${span}" class="align-center group-th">${escapeHtml(groupName)}</th>`,
    );
    i += span;
  }
  return `<thead><tr>${topCells.join('')}</tr><tr>${subCells.join('')}</tr></thead>`;
}

export function buildFormalDocumentHtml(
  spec: FormalDocumentSpec,
  overrideOrientation?: FormalPrintOrientation,
  colorMode: FormalPrintColorMode = 'color',
  paperSize: FormalPrintPaperSize = 'A4',
): string {
  const orientation = overrideOrientation ?? spec.orientation ?? 'landscape';
  const pageMargin = paperSize === 'A5' ? '5mm' : '8mm';
  const sheetHeight = paperSize === 'A5'
    ? (orientation === 'landscape' ? '136mm' : '198mm')
    : (orientation === 'landscape' ? '190mm' : '274mm');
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
      const thead = buildFormalTheadHtml(sec.columns);
      const totalsRow = sec.totals
        ? `<tr class="totals-row">${sec.columns
            .map(
              (c) =>
                `<td class="align-${c.align ?? 'left'}">${escapeHtml(
                  formatFormalCell(sec.totals?.[c.key], c.format),
                )}</td>`,
            )
            .join('')}</tr>`
        : '';
      const tbody =
        sec.rows.length === 0
          ? `<tbody><tr><td colspan="${Math.max(1, sec.columns.length)}" class="empty-cell">No records found.</td></tr>${totalsRow}</tbody>`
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
              .join('')}${totalsRow}</tbody>`;
      return `<section class="doc-section">${heading}<table>${thead}${tbody}</table></section>`;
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

  const isInvoice = spec.layoutMode === 'invoice';
  const branchAddress = spec.branchAddress ?? DEFAULT_BRANCH_ADDRESS;
  const branchPhone = spec.branchPhone ?? DEFAULT_BRANCH_PHONE;
  const totalItemCount = spec.sections.reduce((sum, sec) => sum + sec.rows.length, 0);
  const isA5 = paperSize === 'A5';
  const invDensity = totalItemCount <= 5
    ? { font: isA5 ? '11.5px' : '13.5px', head: isA5 ? '9px' : '10.5px', pad: isA5 ? '6px 9px' : '10px 14px', foot: isA5 ? '11px' : '13px', words: isA5 ? '12.5px' : '15px', tot: isA5 ? '10.5px' : '12px', net: isA5 ? '12.5px' : '14.5px', sig: isA5 ? '9px' : '10.5px', meta: isA5 ? '10px' : '11.5px', metaTitle: isA5 ? '11.5px' : '13.5px' }
    : totalItemCount <= 9
      ? { font: isA5 ? '10px' : '12px', head: isA5 ? '8.5px' : '9.8px', pad: isA5 ? '4px 7px' : '7px 11px', foot: isA5 ? '10px' : '11.5px', words: isA5 ? '11.5px' : '13.5px', tot: isA5 ? '9.5px' : '11px', net: isA5 ? '11.5px' : '13.5px', sig: isA5 ? '8.5px' : '10px', meta: isA5 ? '9.5px' : '11px', metaTitle: isA5 ? '10.5px' : '12.5px' }
      : { font: isA5 ? '8.8px' : '10px', head: isA5 ? '7.8px' : '8.8px', pad: isA5 ? '2.5px 6px' : '4px 8px', foot: isA5 ? '8.8px' : '10px', words: isA5 ? '10.5px' : '12px', tot: isA5 ? '8.8px' : '10px', net: isA5 ? '10.5px' : '12px', sig: isA5 ? '8px' : '9px', meta: isA5 ? '8.8px' : '10px', metaTitle: isA5 ? '10px' : '11.5px' };

  // Wide report tables (e.g. Vehicle Cost / Investor Fund with the From Investor and
  // From Running Capital columns) need a denser layout so every column and amount prints
  // fully on one page instead of overflowing or wrapping mid-number.
  const maxReportColumns = spec.sections.reduce((max, sec) => Math.max(max, sec.columns.length), 0);
  const wideTableCss = !isInvoice && maxReportColumns >= 9
    ? (() => {
        const veryWide = maxReportColumns >= 11;
        const cellFont = veryWide ? (isA5 ? '7.6px' : '8.6px') : (isA5 ? '8px' : '9.2px');
        const headFont = veryWide ? (isA5 ? '6.8px' : '7.8px') : (isA5 ? '7.2px' : '8.4px');
        const cellPad = veryWide ? '3px 3px' : '4px 4px';
        return `
    table:not(.inv-table) th, table:not(.inv-table) td { font-size: ${cellFont}; padding: ${cellPad}; }
    table:not(.inv-table) th { font-size: ${headFont}; letter-spacing: 0; }
    table:not(.inv-table) td.align-right, table:not(.inv-table) td.align-center { white-space: nowrap; }
    `;
      })()
    : '';

  const invoiceSectionsHtml = spec.sections
    .map((sec) => {
      const thead = buildFormalTheadHtml(sec.columns);
      const totalsRow = sec.totals
        ? `<tr class="totals-row">${sec.columns
            .map(
              (c) =>
                `<td class="align-${c.align ?? 'left'}">${escapeHtml(
                  formatFormalCell(sec.totals?.[c.key], c.format),
                )}</td>`,
            )
            .join('')}</tr>`
        : '';
      const tbody =
        sec.rows.length === 0
          ? `<tbody><tr><td colspan="${Math.max(1, sec.columns.length)}" class="empty-cell">No records found.</td></tr><tr class="inv-spacer">${sec.columns.map(() => '<td></td>').join('')}</tr>${totalsRow}</tbody>`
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
              .join('')}<tr class="inv-spacer">${sec.columns.map(() => '<td></td>').join('')}</tr>${totalsRow}</tbody>`;
      return `<section class="inv-table-wrap"><table class="inv-table">${thead}${tbody}</table></section>`;
    })
    .join('');

  const invoiceBottomHtml = isInvoice
    ? `<div class="inv-bottom-grid">
        <div class="inv-words-box">
          ${spec.workSummary
            ? `<div class="inv-work-inline">
                <div class="inv-words-label">Vehicle Work Summary (Internal Record)</div>
                <div class="inv-work-row">
                  <span><strong>${escapeHtml(String(spec.workSummary.workerCount))}</strong>Workers</span>
                  <span><strong>${escapeHtml(String(spec.workSummary.workDays))}</strong>Work Days</span>
                  <span><strong>${escapeHtml(String(spec.workSummary.workerDays))}</strong>Worker-Days</span>
                </div>
              </div>`
            : ''}
          ${spec.amountInWords
            ? `<div>
                <div class="inv-words-label">${escapeHtml(spec.amountInWordsLabel ?? 'Amount in Words')}</div>
                <div class="inv-words-text">${escapeHtml(spec.amountInWords)}</div>
              </div>`
            : ''}
          ${spec.leftFooterNote ? `<div class="inv-left-note">${escapeHtml(spec.leftFooterNote)}</div>` : ''}
          ${spec.notes && spec.notes.length > 0 ? `<div class="inv-left-note">${spec.notes.map((n) => escapeHtml(n)).join(' · ')}</div>` : ''}
        </div>
        <div class="inv-totals-box">
          ${(spec.summaryRows ?? [])
            .map(
              (row) =>
                `<div class="inv-tot-row${row.emphasize ? ' inv-tot-strong' : ''}"><span>${escapeHtml(row.label)}</span><span>${escapeHtml(row.value)}</span></div>`,
            )
            .join('')}
        </div>
      </div>`
    : '';

  const invoiceSigHtml = isInvoice
    ? `<div class="inv-sig-row">
        <div class="inv-sig-cell inv-sig-left">
          <div class="inv-sig-line"></div>
          <div>${escapeHtml(spec.signatures?.[0] ?? "Customer's Seal & Signature")}</div>
        </div>
        <div class="inv-sig-cell inv-sig-right">
          <div class="inv-sig-line"></div>
          <div class="inv-sig-co">${escapeHtml(spec.companyName)}</div>
          <div class="inv-sig-auth">${escapeHtml(spec.signatures?.[1] ?? 'Authorized Signatory')}</div>
        </div>
      </div>`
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
    @page { size: ${paperSize} ${orientation}; margin: ${pageMargin}; }
    * { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    html, body {
      margin: 0;
      padding: 2px;
      background: #ffffff;
      color: #000000;
      font-family: 'Outfit', 'Noto Sans Malayalam', system-ui, -apple-system, sans-serif;
      font-size: 10.5px;
      line-height: 1.38;
    }
    @media print {
      html, body { padding: 0; margin: 0; }
      .sheet { width: calc(100% - 1pt); margin: 0 auto; }
    }
    .sheet {
      width: 100%;
      max-width: 100%;
      background: #ffffff;
      color: #000000;
      border: 0.9pt solid #27272a;
      display: flex;
      flex-direction: column;
    }
    .doc-header {
      position: relative;
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 92px;
      padding: 12px 24px 10px;
      border-bottom: 0.75pt solid #27272a;
      background: transparent;
    }
    .logo-wrap {
      position: absolute;
      left: 20px;
      top: 50%;
      transform: translateY(-50%);
      display: flex;
      align-items: center;
      justify-content: flex-start;
    }
    .header-logo {
      max-height: 76px;
      max-width: 130px;
      width: auto;
      object-fit: contain;
      filter: contrast(1.04);
    }
    .company-center {
      text-align: center;
      width: 100%;
      padding: 0 140px;
    }
    .company-name {
      font-size: 24px;
      font-weight: 700;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      margin: 0;
      line-height: 1.1;
      color: #09090b;
    }
    .branch-sub {
      font-size: 10.5px;
      font-weight: 500;
      letter-spacing: 0.05em;
      text-transform: uppercase;
      color: #3f3f46;
      margin-top: 2px;
    }
    .meta-bar {
      display: grid;
      grid-template-columns: 1fr 1.15fr 1fr;
      border-bottom: 0.75pt solid #27272a;
      font-size: ${invDensity.meta};
      background: transparent;
    }
    .meta-bar-cell {
      padding: 8px 14px;
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
    }
    .meta-bar-cell.meta-bar-center {
      justify-content: center;
      text-align: center;
      font-size: ${invDensity.metaTitle};
      font-weight: 600;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      border-left: 0.75pt solid #a1a1aa;
      border-right: 0.75pt solid #a1a1aa;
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
    th.group-th { border-bottom: 1px solid #cbd5e1; padding-bottom: 2px; }
    th.sub-th { font-size: 0.9em; padding-top: 2px; }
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
    ${wideTableCss}
    tfoot { display: table-row-group; }
    tfoot td, tr.totals-row td {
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
    /* Formal Boxed Invoice Mode (matches Image 2 exactly) */
    .inv-banner {
      background: transparent;
      color: #111111;
      border-bottom: 0.75pt solid #a1a1aa;
      font-size: 8.5px;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-align: center;
      padding: 4px 10px;
      text-transform: uppercase;
    }
    .inv-sheet {
      height: ${sheetHeight};
      min-height: ${sheetHeight};
    }
    .inv-table-wrap {
      flex: 1;
      min-height: 0;
      display: flex;
      flex-direction: column;
      padding: 0;
      background: transparent;
    }
    table.inv-table {
      width: 100%;
      height: 100%;
      border-collapse: collapse;
      border: none;
      font-variant-numeric: tabular-nums;
      background: transparent;
    }
    table.inv-table th, table.inv-table td {
      border: none;
      border-right: 0.5pt solid #d4d4d8;
      border-bottom: 0.5pt solid #e4e4e7;
      padding: ${invDensity.pad};
      font-size: ${invDensity.font};
      background: transparent;
      color: #18181b;
      vertical-align: middle;
    }
    table.inv-table th:last-child, table.inv-table td:last-child { border-right: none; }
    table.inv-table thead th {
      background: #fafafa;
      border-right: 0.5pt solid #d4d4d8;
      border-bottom: 0.75pt solid #27272a;
      font-size: ${invDensity.head};
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }
    table.inv-table tbody tr.inv-spacer td {
      height: 100%;
      min-height: 6mm;
      border-bottom: none;
      padding: 0;
    }
    table.inv-table tfoot td, table.inv-table tr.totals-row td {
      border-top: 0.75pt solid #27272a;
      border-right: 0.5pt solid #d4d4d8;
      border-bottom: none;
      font-weight: 600;
      font-size: ${invDensity.foot};
      padding: ${invDensity.pad};
      background: transparent;
    }
    table.inv-table tfoot td:last-child { border-right: none; }
    .inv-bottom-grid {
      display: grid;
      grid-template-columns: 1.32fr 1fr;
      border-top: 0.75pt solid #27272a;
      background: transparent;
      break-inside: avoid;
    }
    .inv-words-box {
      padding: 12px 18px;
      border-right: 0.5pt solid #d4d4d8;
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 10px;
    }
    .inv-words-label {
      font-size: 8px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.09em;
      color: #71717a;
      margin-bottom: 3px;
    }
    .inv-words-text {
      font-size: ${invDensity.words};
      font-weight: 600;
      color: #09090b;
      letter-spacing: -0.01em;
    }
    .inv-work-inline {
      border-bottom: 1px solid #e4e4e7;
      padding-bottom: 8px;
    }
    .inv-work-row {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 18px;
      font-size: 10.5px;
      color: #52525b;
    }
    .inv-work-row strong {
      font-size: 13.5px;
      font-weight: 700;
      color: #09090b;
      margin-right: 4px;
      font-variant-numeric: tabular-nums;
    }
    .inv-left-note {
      font-size: 9.5px;
      color: #52525b;
      line-height: 1.4;
    }
    .inv-totals-box {
      padding: 12px 20px;
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 6px;
    }
    .inv-tot-row {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      font-size: ${invDensity.tot};
      color: #3f3f46;
      font-variant-numeric: tabular-nums;
    }
    .inv-tot-row span:last-child {
      font-weight: 600;
      color: #09090b;
      white-space: nowrap;
    }
    .inv-tot-row.inv-tot-strong {
      font-weight: 600;
      font-size: ${invDensity.net};
      color: #09090b;
      border-top: 0.75pt solid #27272a;
      border-bottom: 0.75pt solid #27272a;
      padding: 6px 0;
      margin: 3px 0;
    }
    .inv-tot-row.inv-tot-strong span:last-child {
      font-weight: 700;
    }
    .inv-sig-row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      border-top: 0.5pt solid #d4d4d8;
      min-height: 58px;
      background: transparent;
      break-inside: avoid;
    }
    .inv-sig-cell {
      padding: 14px 20px 11px;
      display: flex;
      flex-direction: column;
      justify-content: flex-end;
      font-size: ${invDensity.sig};
    }
    .inv-sig-left {
      border-right: 0.5pt solid #d4d4d8;
      font-weight: 500;
      color: #3f3f46;
    }
    .inv-sig-right {
      align-items: flex-end;
      text-align: right;
      color: #09090b;
    }
    .inv-sig-line {
      border-top: 0.6pt solid #a1a1aa;
      margin-bottom: 5px;
      width: 190px;
    }
    .inv-sig-right .inv-sig-line { margin-left: auto; }
    .inv-sig-co { font-weight: 700; text-transform: uppercase; font-size: 10px; }
    .inv-sig-auth { font-weight: 400; font-size: 8.5px; color: #52525b; }
  </style>
</head>
<body>
  <main class="sheet${isInvoice ? ' inv-sheet' : ''}">
    ${isInvoice && spec.internalBanner ? `<div class="inv-banner">${escapeHtml(spec.internalBanner)}</div>` : ''}
    <header class="doc-header">
      <div class="logo-wrap">
        <img class="header-logo" src="${escapeHtml(logoSrc)}" alt="${escapeHtml(spec.companyName)}" />
      </div>
      <div class="company-center">
        <h1 class="company-name">${escapeHtml(spec.companyName)}</h1>
        <div class="branch-sub">${escapeHtml(branchAddress)}</div>
        <div class="branch-sub" style="font-weight:600;color:#09090b;">${escapeHtml(branchPhone)}</div>
        ${spec.branchName && !isInvoice ? `<div class="branch-sub" style="font-size:9.5px;">BRANCH: ${escapeHtml(spec.branchName)}</div>` : ''}
        ${spec.investorName && !isInvoice ? `<div class="branch-sub" style="font-size:9.5px;">INVESTOR: ${escapeHtml(spec.investorName)}</div>` : ''}
      </div>
    </header>
    <div class="meta-bar">
      <div class="meta-bar-cell">
        <span class="meta-bar-label">${escapeHtml(spec.partyLabel ?? 'Details')}</span>
        <span class="meta-bar-value">${escapeHtml(spec.partyValue ?? spec.subtitle ?? spec.branchName ?? spec.companyName)}</span>
      </div>
      <div class="meta-bar-cell meta-bar-center">${escapeHtml(spec.title)}</div>
      <div class="meta-bar-cell meta-bar-right">
        <div><div class="meta-bar-label">${escapeHtml(spec.invoiceNoLabel ?? 'Ref No')}</div><div class="meta-bar-value">${escapeHtml(spec.documentCode || '—')}</div></div>
        <div><div class="meta-bar-label">${escapeHtml(spec.invoiceDateLabel ?? 'Date')}</div><div class="meta-bar-value">${escapeHtml(spec.invoiceDateValue ?? generatedLabel.split(',')[0])}</div></div>
      </div>
    </div>
    ${isInvoice
      ? `${invoiceSectionsHtml}${invoiceBottomHtml}${invoiceSigHtml}`
      : `${metadataHtml}${kpiHtml}${sectionsHtml}${notesHtml}${signaturesHtml}<footer class="doc-footer"><span>Generated: ${escapeHtml(generatedLabel)}</span><span>VIRMS Official Statement</span></footer>`}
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
  branchAddress?: string;
  branchPhone?: string;
  workSummary?: { workerCount: number; workDays: number; workerDays: number } | null;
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
    post_settlement_company_cost?: string;
    unfunded_purchase_cost?: string;
    sale_price: string | null;
    actual_net_collection: string;
    buyer_receivable: string | null;
    buyer_refund_payable?: string | null;
    calculated_result: string | null;
    investor_share_percentage_snapshot: string | null;
    investor_responsibility?: { investor_name: string | null } | null;
    suggested_loss_split?: { investor_loss: string; company_loss: string } | null;
    confirmed_result?: VehicleConfirmedResult | null;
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
    discount_amount?: string;
    discount_reason?: string;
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
  const expenseCost = financialPosition?.vehicle_expense_cost ?? expenses.filter((e) => !e.is_reversed).reduce((s, e) => s + (Number(e.amount) || 0), 0).toFixed(2);
  const totalVehicleCost = financialPosition?.total_vehicle_cost ?? (
    purchaseCost !== null ? (Number(purchaseCost) + Number(expenseCost)).toFixed(2) : expenseCost
  );
  const investorName = financialPosition?.investor_responsibility?.investor_name ?? (purchase?.investor_id ? 'Linked Investor' : 'Company / Running Capital');
  const investorShare = financialPosition?.investor_share_percentage_snapshot ?? purchase?.investor_share_percentage_snapshot ?? null;
  const salePrice = sale?.sale_price ?? financialPosition?.sale_price ?? null;
  const grossProfit = salePrice !== null && purchaseCost !== null
    ? (Number(salePrice) - Number(purchaseCost)).toFixed(2)
    : null;
  const confirmed = financialPosition?.confirmed_result ?? null;
  const netResult = confirmed?.result_amount
    ?? financialPosition?.calculated_result
    ?? (salePrice !== null ? (Number(salePrice) - Number(totalVehicleCost)).toFixed(2) : null);

  const activeExpenses = expenses.filter((exp) => !exp.is_reversed);
  let totalQty = 0;
  let totalWholesale = 0;
  let totalRetail = 0;
  let totalFitting = 0;
  let totalRecorded = 0;
  let totalPaid = 0;

  const rows: Array<Record<string, string | number | null | undefined>> = [];
  if (purchaseCost !== null && Number(purchaseCost) > 0) {
    totalQty += 1;
    totalWholesale += Number(purchaseCost);
    totalRecorded += Number(purchaseCost);
    rows.push({
      sn: String(rows.length + 1),
      description: `Vehicle Purchase (${vehicle.registration} · ${vehicle.model})`,
      qty: '1.00',
      purchase_cost: formatFormalINR(purchaseCost),
      retail_price: salePrice !== null ? formatFormalINR(salePrice) : '—',
      fitting: '—',
      profit: grossProfit !== null ? formatFormalINR(grossProfit) : '—',
      paid_due: sale ? `${formatFormalINR(sale.net_received)} / ${formatFormalINR(sale.receivable)}` : '—',
    });
  }

  for (const exp of activeExpenses) {
    const isInv = Boolean(exp.inventory_product_id || exp.inventory_product_name);
    const qty = Number(exp.inventory_quantity ?? '1');
    const safeQty = Number.isFinite(qty) ? qty : 1;
    totalQty += safeQty;
    const pUnit = isInv ? resolveExpensePurchaseUnit(exp) : null;
    const rUnit = isInv ? resolveExpenseRetailUnit(exp) : null;
    const pTotal =
      isInv && exp.inventory_price_type === 'PURCHASE' && exp.amount && Number.isFinite(Number(exp.amount))
        ? Math.max(0, Number(exp.amount) - Number(exp.fitting_charge ?? '0'))
        : pUnit !== null
        ? Number(pUnit) * safeQty
        : Number(exp.amount || '0');
    const rTotal = rUnit !== null ? Number(rUnit) * safeQty : null;
    const fitVal = isInv ? Number(exp.fitting_charge ?? '0') : 0;
    const lineProfit = rTotal !== null ? rTotal + fitVal - pTotal : null;
    const recVal = Number(exp.amount || '0');
    const paidVal = Number(exp.net_paid || '0');
    const dueVal = Math.max(0, recVal - paidVal);

    totalWholesale += pTotal;
    if (rTotal !== null) totalRetail += rTotal;
    totalFitting += fitVal;
    totalRecorded += recVal;
    totalPaid += paidVal;

    rows.push({
      sn: String(rows.length + 1),
      description: isInv
        ? `${exp.inventory_product_name || exp.description} × ${exp.inventory_quantity ?? '1'}`
        : `${exp.description || 'Expense'} (${fmtDate(exp.effective_at)})`,
      qty: safeQty.toFixed(2),
      purchase_cost: formatFormalINR(pTotal.toFixed(2)),
      retail_price: rTotal !== null ? formatFormalINR(rTotal.toFixed(2)) : '—',
      fitting: isInv ? formatFormalINR(fitVal.toFixed(2)) : '—',
      profit: lineProfit !== null ? formatFormalINR(lineProfit.toFixed(2)) : '—',
      paid_due: `${formatFormalINR(paidVal.toFixed(2))} / ${formatFormalINR(dueVal.toFixed(2))}`,
    });
  }

  const invFund = financialPosition?.investor_fund_cost ?? purchase?.investor_fund_amount ?? '0.00';
  const runCap = financialPosition?.running_capital_cost ?? purchase?.running_capital_amount ?? '0.00';
  const postSettle = financialPosition?.post_settlement_company_cost ?? '0.00';
  const unfunded = financialPosition?.unfunded_purchase_cost ?? '0.00';
  const fundingParts: string[] = [
    `Investor: ${investorShare ? `${investorName} (${investorShare}%)` : investorName}`,
    `Investor Fund: ${formatFormalINR(invFund)}`,
    `Running Capital: ${formatFormalINR(runCap)}`,
  ];
  if (Number(postSettle) > 0) fundingParts.push(`Post-Settlement: ${formatFormalINR(postSettle)}`);
  if (Number(unfunded) > 0) fundingParts.push(`Unfunded: ${formatFormalINR(unfunded)}`);

  const summaryRows: Array<{ label: string; value: string; emphasize?: boolean }> = [
    { label: 'Purchase Cost', value: purchaseCost !== null ? formatFormalINR(purchaseCost) : '—' },
    { label: 'Vehicle Expenses', value: formatFormalINR(expenseCost) },
    { label: 'Total Vehicle Cost', value: formatFormalINR(totalVehicleCost) },
  ];
  if (salePrice !== null) {
    summaryRows.push({ label: 'Sale Price', value: formatFormalINR(salePrice) });
  }
  if (grossProfit !== null) {
    summaryRows.push({ label: 'Gross Profit (Sale − Purchase)', value: formatFormalINR(grossProfit) });
  }
  if (netResult !== null) {
    const netLabel = confirmed?.result_kind === 'LOSS' || Number(netResult) < 0 ? 'Net Loss' : 'Net Profit';
    summaryRows.push({ label: netLabel, value: formatFormalINR(netResult), emphasize: true });
  }
  if (confirmed) {
    summaryRows.push(
      { label: 'Investor Share', value: formatFormalINR(confirmed.investor_share_amount) },
      { label: 'Investor Paid / Remaining', value: `${formatFormalINR(confirmed.investor_profit_paid)} / ${formatFormalINR(confirmed.investor_profit_remaining)}` },
      { label: 'Company Share', value: formatFormalINR(confirmed.company_share_amount) },
    );
    if (confirmed.investor_loss_offset_applied && Number(confirmed.investor_loss_offset_applied) > 0) {
      summaryRows.push({ label: 'Loss Offset Applied', value: formatFormalINR(confirmed.investor_loss_offset_applied) });
    }
    if (confirmed.investor_overdraft_refill_applied && Number(confirmed.investor_overdraft_refill_applied) > 0) {
      summaryRows.push({ label: 'Overdraft Refill Applied', value: formatFormalINR(confirmed.investor_overdraft_refill_applied) });
    }
    if (confirmed.investor_future_adjustment_applied && Number(confirmed.investor_future_adjustment_applied) > 0) {
      summaryRows.push({ label: 'Future Adjustment Applied', value: formatFormalINR(confirmed.investor_future_adjustment_applied) });
    }
  } else if (financialPosition?.suggested_loss_split) {
    summaryRows.push({
      label: 'Suggested Loss Split (Inv / Co)',
      value: `${formatFormalINR(financialPosition.suggested_loss_split.investor_loss)} / ${formatFormalINR(financialPosition.suggested_loss_split.company_loss)}`,
    });
  }
  summaryRows.push({
    label: 'Received / Balance',
    value: `${formatFormalINR(sale?.net_received ?? financialPosition?.actual_net_collection ?? '0.00')} / ${formatFormalINR(sale?.receivable ?? financialPosition?.buyer_receivable ?? '0.00')}`,
  });

  const sections: FormalPrintSection[] = [
    {
      columns: [
        { key: 'sn', label: 'S/n', align: 'center', format: 'text' },
        { key: 'description', label: 'Description / Part', align: 'left', format: 'text' },
        { key: 'qty', label: 'Qty', align: 'right', format: 'text' },
        { key: 'purchase_cost', label: 'Wholesale', align: 'right', format: 'text' },
        { key: 'retail_price', label: 'Retail', align: 'right', format: 'text' },
        { key: 'fitting', label: 'Fitting', align: 'right', format: 'text' },
        { key: 'profit', label: 'Profit', align: 'right', format: 'text' },
        { key: 'paid_due', label: 'Paid / Due', align: 'right', format: 'text' },
      ],
      rows,
      totals: {
        sn: '',
        description: `Total (${rows.length} ${rows.length === 1 ? 'item' : 'items'})`,
        qty: totalQty.toFixed(2),
        purchase_cost: formatFormalINR(totalWholesale.toFixed(2)),
        retail_price: totalRetail > 0 ? formatFormalINR(totalRetail.toFixed(2)) : '—',
        fitting: formatFormalINR(totalFitting.toFixed(2)),
        profit: netResult !== null ? formatFormalINR(netResult) : '—',
        paid_due: `${formatFormalINR(totalPaid.toFixed(2))} / ${formatFormalINR(Math.max(0, totalRecorded - totalPaid).toFixed(2))}`,
      },
    },
  ];

  const wordsTarget = salePrice ?? totalVehicleCost;
  const partyVal = sale
    ? `${vehicle.registration} · ${sale.buyer_name}${sale.buyer_phone ? ` (${sale.buyer_phone})` : ''}`
    : `${vehicle.registration} · ${vehicle.model}`;

  return {
    companyName: input.companyName ?? 'VIRMS',
    branchName: vehicle.branch_name,
    branchAddress: input.branchAddress,
    branchPhone: input.branchPhone,
    layoutMode: 'invoice',
    internalBanner: 'INTERNAL OFFICE COPY — DO NOT HAND TO CUSTOMER · INCLUDES WHOLESALE COST, PROFIT & INVESTOR SHARE',
    title: 'Office / Internal Copy',
    partyLabel: 'Vehicle / Buyer',
    partyValue: partyVal,
    invoiceNoLabel: 'Ref No',
    documentCode: `OFF-${vehicle.id.slice(0, 8).toUpperCase()}`,
    invoiceDateLabel: 'Date',
    invoiceDateValue: sale ? fmtDate(sale.sold_at) : (purchase ? fmtDate(purchase.purchased_at) : undefined),
    orientation: 'landscape',
    workSummary: input.workSummary ?? null,
    amountInWordsLabel: salePrice !== null ? 'Amount in Words (Sale Price)' : 'Amount in Words (Total Cost)',
    amountInWords: amountInWords(wordsTarget),
    leftFooterNote: fundingParts.join(' · '),
    summaryRows,
    sections,
    signatures: ['Accountant Verification', 'Authorized Signatory (Office Copy)'],
  };
}

export function buildVehicleCustomerPrintSpec(input: VehicleDualPrintInput): FormalDocumentSpec {
  const { vehicle, expenses, sale } = input;
  const fmtDate = input.formatDate ?? ((v: string) => v.slice(0, 10));

  const activeExpenses = expenses.filter((exp) => !exp.is_reversed);
  let totalQty = 0;
  let itemsTotal = 0;
  let hasAllTotals = true;

  const rows: Array<Record<string, string | number | null | undefined>> = [];

  if (sale) {
    const saleNum = Number(sale.sale_price);
    totalQty += 1;
    if (Number.isFinite(saleNum)) itemsTotal += saleNum;
    rows.push({
      sn: String(rows.length + 1),
      description: `Vehicle Sale — ${vehicle.registration} · ${vehicle.model}`,
      qty: '1.00',
      rate: formatFormalINR(sale.sale_price),
      discount: '0.00',
      total: formatFormalINR(sale.sale_price),
    });
  }

  for (const exp of activeExpenses) {
    const isInv = Boolean(exp.inventory_product_id || exp.inventory_product_name);
    if (isInv) {
      const qty = Number(exp.inventory_quantity ?? '1');
      const safeQty = Number.isFinite(qty) ? qty : 1;
      const retailUnit = resolveExpenseRetailUnit(exp);
      const fitting = Number(exp.fitting_charge ?? '0');
      const safeFit = Number.isFinite(fitting) ? fitting : 0;
      const partTotal = retailUnit !== null ? Number(retailUnit) * safeQty : null;
      const lineTotal = partTotal !== null ? partTotal + safeFit : null;
      totalQty += safeQty;
      if (lineTotal !== null) itemsTotal += lineTotal;
      else hasAllTotals = false;
      rows.push({
        sn: String(rows.length + 1),
        description: exp.inventory_product_name || exp.description || 'Accessory / Part',
        qty: safeQty.toFixed(2),
        rate: retailUnit !== null ? formatFormalINR(retailUnit) : '—',
        discount: '0.00',
        total: lineTotal !== null ? formatFormalINR(lineTotal.toFixed(2)) : '—',
      });
    } else {
      const amt = Number(exp.amount ?? '0');
      totalQty += 1;
      if (Number.isFinite(amt)) itemsTotal += amt;
      else hasAllTotals = false;
      rows.push({
        sn: String(rows.length + 1),
        description: exp.description || 'Expense',
        qty: '1.00',
        rate: Number.isFinite(amt) ? formatFormalINR(amt.toFixed(2)) : '—',
        discount: '0.00',
        total: Number.isFinite(amt) ? formatFormalINR(amt.toFixed(2)) : '—',
      });
    }
  }

  const netAmountStr = sale
    ? sale.sale_price
    : hasAllTotals && rows.length > 0
      ? itemsTotal.toFixed(2)
      : '0.00';
  const saleDiscountNum = sale && sale.discount_amount ? Number(sale.discount_amount) : 0;
  const discountNum = Number.isFinite(saleDiscountNum) && saleDiscountNum > 0 ? saleDiscountNum : 0;
  const discountStr = discountNum.toFixed(2);
  const netNum = Number(netAmountStr);
  const grossStr = Number.isFinite(netNum) ? (netNum + discountNum).toFixed(2) : netAmountStr;
  const receivedStr = sale ? sale.net_received : '0.00';
  const balanceStr = sale ? sale.receivable : netAmountStr;

  const receiptRefs = sale?.receipts && sale.receipts.length > 0
    ? `Payments: ${sale.receipts.map((rec) => `${rec.reference || 'Receipt'} (${formatFormalINR(rec.amount)})`).join(' · ')}`
    : undefined;

  const buyerDisplay = sale
    ? `${vehicle.registration} · ${sale.buyer_name}${sale.buyer_phone ? ` (${sale.buyer_phone})` : ''}`
    : `${vehicle.registration} · ${vehicle.model}`;

  const sections: FormalPrintSection[] = [
    {
      columns: [
        { key: 'sn', label: 'S/N', align: 'center', format: 'text' },
        { key: 'description', label: 'Description of Goods', align: 'left', format: 'text' },
        { key: 'qty', label: 'Qty', align: 'right', format: 'text' },
        { key: 'rate', label: 'Rate', align: 'right', format: 'text' },
        { key: 'discount', label: 'Discount', align: 'right', format: 'text' },
        { key: 'total', label: 'Total', align: 'right', format: 'text' },
      ],
      rows,
      totals: {
        sn: '',
        description: `Total (${rows.length} ${rows.length === 1 ? 'item' : 'items'})`,
        qty: totalQty.toFixed(2),
        rate: '',
        discount: formatFormalINR(discountStr),
        total: formatFormalINR(netAmountStr),
      },
    },
  ];

  return {
    companyName: input.companyName ?? 'VIRMS',
    branchName: sale?.branch_name ?? vehicle.branch_name,
    branchAddress: input.branchAddress,
    branchPhone: input.branchPhone,
    layoutMode: 'invoice',
    title: sale ? 'Customer Bill (Customer Copy)' : 'Estimate Bill (Customer Copy)',
    partyLabel: 'Buyer',
    partyValue: buyerDisplay,
    invoiceNoLabel: 'Invoice No',
    documentCode: sale ? `CUST-${sale.id.slice(0, 8).toUpperCase()}` : `CUST-${vehicle.id.slice(0, 8).toUpperCase()}`,
    invoiceDateLabel: 'Date',
    invoiceDateValue: sale ? fmtDate(sale.sold_at) : undefined,
    orientation: 'landscape',
    amountInWordsLabel: 'Amount in Words',
    amountInWords: amountInWords(netAmountStr),
    leftFooterNote: receiptRefs,
    summaryRows: [
      ...(discountNum > 0 ? [{ label: 'Gross Amount', value: formatFormalINR(grossStr) }] : []),
      { label: 'Discount', value: formatFormalINR(discountStr) },
      { label: 'Received Amt', value: formatFormalINR(receivedStr) },
      { label: 'Net Amount', value: formatFormalINR(netAmountStr), emphasize: true },
      { label: 'Balance Amt', value: formatFormalINR(balanceStr) },
    ],
    sections,
    signatures: ["Customer's Seal & Signature", 'Authorized Signatory'],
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
      ...(Number(purchase.discount_amount ?? '0') > 0
        ? [
            { label: 'Gross Cost', value: formatFormalINR(purchase.gross_purchase_cost ?? (Number(purchase.purchase_cost) + Number(purchase.discount_amount ?? '0')).toFixed(2)) },
            { label: 'Discount', value: formatFormalINR(purchase.discount_amount ?? '0.00') },
          ]
        : []),
      { label: 'Purchase Cost', value: formatFormalINR(purchase.purchase_cost) },
      { label: 'Paid So Far', value: formatFormalINR(purchase.seller_paid) },
      { label: 'Remaining Due', value: formatFormalINR(purchase.seller_payable) },
      { label: 'Investor Fund', value: formatFormalINR(purchase.investor_fund_amount) },
    ],
    sections,
    signatures: ['Prepared By', 'Seller Signature'],
  };
}
