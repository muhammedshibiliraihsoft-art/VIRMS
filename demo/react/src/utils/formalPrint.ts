import { escapeHtml, printHtml } from './garagePrint';

export type FormalPrintOrientation = 'portrait' | 'landscape';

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

export function buildFormalDocumentHtml(
  spec: FormalDocumentSpec,
  overrideOrientation?: FormalPrintOrientation,
): string {
  const orientation = overrideOrientation ?? spec.orientation ?? 'portrait';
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
                    .map(
                      (c) =>
                        `<td class="align-${c.align ?? 'left'}">${escapeHtml(
                          formatFormalCell(row[c.key], c.format),
                        )}</td>`,
                    )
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
    @page { size: A4 ${orientation}; margin: 12mm; }
    * { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    html, body {
      margin: 0;
      padding: 0;
      background: #ffffff;
      color: #000000;
      font-family: 'Outfit', 'Noto Sans Malayalam', system-ui, -apple-system, sans-serif;
      font-size: 11px;
      line-height: 1.4;
    }
    .sheet {
      width: 100%;
      background: #ffffff;
      color: #000000;
      padding: 4px 2px;
    }
    .doc-header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      border-bottom: 1.5px solid #000000;
      padding-bottom: 10px;
      margin-bottom: 10px;
    }
    .company-name {
      font-size: 16px;
      font-weight: 800;
      letter-spacing: 0.02em;
      text-transform: uppercase;
      margin: 0;
    }
    .branch-sub {
      font-size: 11px;
      font-weight: 600;
      margin-top: 2px;
    }
    .doc-title-block {
      text-align: right;
    }
    .doc-title {
      font-size: 15px;
      font-weight: 800;
      margin: 0;
    }
    .doc-subtitle {
      font-size: 10px;
      margin: 2px 0 0;
      color: #18181b;
    }
    .doc-code {
      font-size: 9.5px;
      font-weight: 700;
      margin-top: 3px;
      font-variant-numeric: tabular-nums;
    }
    .meta-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      border: 1px solid #000000;
      margin-bottom: 10px;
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
      grid-template-columns: repeat(3, 1fr);
      gap: 24px;
      margin-top: 28px;
      break-inside: avoid;
    }
    .sig-box { text-align: center; }
    .sig-line {
      border-top: 1px solid #000000;
      margin-bottom: 4px;
    }
    .sig-label {
      font-size: 9.5px;
      font-weight: 700;
    }
    .doc-footer {
      margin-top: 14px;
      padding-top: 6px;
      border-top: 1px solid #000000;
      display: flex;
      justify-content: space-between;
      font-size: 9px;
    }
  </style>
</head>
<body>
  <main class="sheet">
    <header class="doc-header">
      <div>
        <h1 class="company-name">${escapeHtml(spec.companyName)}</h1>
        ${spec.branchName ? `<div class="branch-sub">Branch: ${escapeHtml(spec.branchName)}</div>` : ''}
      </div>
      <div class="doc-title-block">
        <div class="doc-title">${escapeHtml(spec.title)}</div>
        ${spec.subtitle ? `<div class="doc-subtitle">${escapeHtml(spec.subtitle)}</div>` : ''}
        ${spec.documentCode ? `<div class="doc-code">Ref: ${escapeHtml(spec.documentCode)}</div>` : ''}
      </div>
    </header>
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
