import { describe, expect, it } from 'vitest';
import { buildFormalCsv, buildFormalDocumentHtml, formatFormalINR } from '../formalPrint';

describe('formalPrint', () => {
  it('renders formal white/black A4 HTML with Outfit and Noto Sans Malayalam fonts and escapes HTML', () => {
    const html = buildFormalDocumentHtml(
      {
        companyName: 'Mullas <Cars>',
        branchName: 'Kochi Branch',
        title: 'Company Consolidated',
        subtitle: 'മലയാളം ടെസ്റ്റ്',
        orientation: 'landscape',
        kpis: [{ label: 'Recognized Income', value: '₹1,25,000.00' }],
        sections: [
          {
            title: 'Branch Breakdown',
            columns: [
              { key: 'branch', label: 'Branch', align: 'left', format: 'text' },
              { key: 'amount', label: 'Amount', align: 'right', format: 'currency' },
            ],
            rows: [{ branch: 'Kochi <script>alert(1)</script>', amount: '125000.50' }],
            totals: { branch: 'Total', amount: '125000.50' },
          },
        ],
      },
      'landscape',
    );

    expect(html).toContain('@page { size: A4 landscape; margin: 12mm; }');
    expect(html).toContain('background: #ffffff;');
    expect(html).toContain('1px solid #000000');
    expect(html).toContain("font-family: 'Outfit', 'Noto Sans Malayalam'");
    expect(html).toContain('Noto+Sans+Malayalam');
    expect(html).toContain('മലയാളം ടെസ്റ്റ്');
    expect(html).not.toContain('<script>alert(1)</script>');
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;');
    expect(html).toContain('₹1,25,000.50');
  });

  it('formats negative and positive INR values without rounding', () => {
    expect(formatFormalINR('125000.75')).toBe('₹1,25,000.75');
    expect(formatFormalINR('-500.25')).toBe('-₹500.25');
    expect(formatFormalINR(null)).toBe('—');
  });

  it('builds UTF-8 BOM CSV with formula neutralization and proper quoting', () => {
    const csv = buildFormalCsv([
      {
        columns: [
          { key: 'name', label: 'Name', format: 'text' },
          { key: 'amt', label: 'Amount', format: 'currency' },
        ],
        rows: [
          { name: '=HYPERLINK("bad")', amt: '-120.50' },
          { name: 'Kochi, Main', amt: '1000.00' },
        ],
      },
    ]);

    expect(csv.startsWith('\uFEFF')).toBe(true);
    expect(csv).toContain("'=HYPERLINK(");
    expect(csv).toContain('"Kochi, Main"');
    expect(csv).toContain('-₹120.50');
  });
});
