import { describe, expect, it } from 'vitest';
import {
  buildFormalCsv,
  buildFormalDocumentHtml,
  buildVehicleCustomerPrintSpec,
  buildVehicleOfficePrintSpec,
  formatFormalINR,
} from '../formalPrint';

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

    expect(html).toContain('@page { size: A4 landscape; margin: 8mm; }');
    expect(html).toContain('background: #ffffff;');
    expect(html).toContain('1px solid #000000');
    expect(html).toContain("font-family: 'Outfit', 'Noto Sans Malayalam'");
    expect(html).toContain('Noto+Sans+Malayalam');
    expect(html).toContain('മലയാളം ടെസ്റ്റ്');
    expect(html).not.toContain('<script>alert(1)</script>');
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;');
    expect(html).toContain('₹1,25,000.50');
    expect(html).toContain('<tr class="totals-row">');
    expect(html).not.toContain('<tfoot>');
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

  it('builds Vehicle Customer Copy strictly without purchase/investor costs and Office Copy with both', () => {
    const input = {
      companyName: 'VIRMS Motors',
      vehicle: {
        id: 'veh-11111111',
        registration: 'KL07DUAL01',
        model: 'Innova Crysta',
        branch_name: 'Kochi Branch',
        is_sold: true,
      },
      purchase: {
        purchase_cost: '500000.00',
        investor_id: 'inv-1',
        investor_fund_amount: '400000.00',
        running_capital_amount: '100000.00',
        investor_share_percentage_snapshot: '40.0000',
        purchased_at: '2026-11-01T10:00:00Z',
      },
      financialPosition: {
        purchase_cost: '500000.00',
        vehicle_expense_cost: '2700.00',
        total_vehicle_cost: '502700.00',
        investor_fund_cost: '400000.00',
        running_capital_cost: '102700.00',
        sale_price: '650000.00',
        actual_net_collection: '450000.00',
        buyer_receivable: '200000.00',
        calculated_result: '147300.00',
        investor_share_percentage_snapshot: '40.0000',
        investor_responsibility: { investor_name: 'Investor Alpha' },
      },
      expenses: [
        {
          effective_at: '2026-11-10T10:00:00Z',
          description: 'Alloy Wheel Set',
          amount: '2700.00',
          net_paid: '2700.00',
          inventory_product_id: 'prod-1',
          inventory_product_name: 'Alloy Wheel',
          inventory_quantity: '2.00',
          inventory_price_type: 'PURCHASE' as const,
          inventory_unit_price: '1200.00',
          inventory_purchase_unit_price: '1200.00',
          inventory_retail_unit_price: '1800.00',
          fitting_charge: '300.00',
        },
      ],
      sale: {
        id: 'sale-11111111',
        branch_name: 'Kochi Branch',
        sale_price: '650000.00',
        buyer_name: 'Arun Kumar',
        buyer_phone: '9876543210',
        sold_at: '2026-12-01T10:00:00Z',
        net_received: '450000.00',
        receivable: '200000.00',
        refund_payable: '0.00',
        receipts: [{ amount: '450000.00', reference: 'SAL-RCPT-1', effective_at: '2026-12-01T10:00:00Z' }],
      },
    };

    const customerHtml = buildFormalDocumentHtml(buildVehicleCustomerPrintSpec(input), 'portrait');
    expect(customerHtml).toContain('Customer Copy');
    expect(customerHtml).toContain('Arun Kumar');
    expect(customerHtml).toContain('₹6,50,000.00');
    expect(customerHtml).toContain('₹1,800.00');
    expect(customerHtml).toContain('₹3,900.00');
    expect(customerHtml).toContain('₹4,50,000.00');
    expect(customerHtml).toContain('₹2,00,000.00');
    expect(customerHtml).not.toContain('Vehicle Purchase Cost');
    expect(customerHtml).not.toContain('Product Purchase Cost');
    expect(customerHtml).not.toContain('5,00,000.00');
    expect(customerHtml).not.toContain('1,200.00');
    expect(customerHtml).not.toContain('2,400.00');
    expect(customerHtml).not.toContain('Investor Alpha');
    expect(customerHtml).not.toContain('Running Capital');
    expect(customerHtml).not.toContain('Total Vehicle Cost');

    const officeHtml = buildFormalDocumentHtml(buildVehicleOfficePrintSpec(input), 'portrait');
    expect(officeHtml).toContain('Office / Internal Copy');
    expect(officeHtml).toContain('Purchase Cost');
    expect(officeHtml).toContain('₹5,00,000.00');
    expect(officeHtml).toContain('Investor Alpha');
    expect(officeHtml).toContain('₹2,400.00');
    expect(officeHtml).toContain('₹3,600.00');
    expect(officeHtml).toContain('₹1,47,300.00');
  });
});
