import { describe, expect, it, vi } from 'vitest';
import type { GaragePrintData } from '../../api/garageApi';
import { billStatus, buildGarageDocument, escapeHtml, formatDateTime, formatMoney, PRINT_DOCUMENTS, PRINT_LAYOUTS, printHtml, selectReceipt } from '../garagePrint';

const projection: GaragePrintData = {
  id: 'aaaaaaaa-1111-4111-8111-111111111111',
  vehicle_id: 'bbbbbbbb-1111-4111-8111-111111111111',
  branch_id: 'cccccccc-1111-4111-8111-111111111111',
  vehicle_registration: 'KL01AB1234',
  vehicle_model: 'Swift',
  branch_name: 'Central Branch',
  context: 'EXTERNAL_CUSTOMER',
  contact_name: 'Rahul <script>alert(1)</script>',
  contact_phone: '9876543210',
  status: 'OPEN',
  status_version: 0,
  created_at: '2026-12-01T10:15:00Z',
  company_name: 'VIRMS Garage',
  customer_charge: '1000.00',
  charge_version: 1,
  received: '400.00',
  outstanding: '600.00',
  customer_cost_total: '250.00',
  charges: [{ id: 'charge-1', version: 1, amount: '1000.00', reason: 'Full service', reference: 'BILL-77', actor_id: 'user', created_at: '2026-12-01T10:15:00Z' }],
  costs: [{ id: 'cost-1', version: 0, description: 'Engine oil', amount: '250.00', paid: '0.00', refunded: '0.00', payable: '250.00', reference: 'VCH-12', actor_id: 'user', created_at: '2026-12-01T10:20:00Z' }],
  receipts: [
    { id: 'receipt-1', event_id: 'event-1', amount: '400.00', reference: 'RCPT-1', effective_at: '2026-12-01T11:00:00Z', actor_id: 'user', is_void: false, account_label: 'Cash', account_type: 'CASH' },
    { id: 'receipt-2', event_id: 'event-2', amount: '50.00', reference: 'RCPT-VOID', effective_at: '2026-12-01T12:00:00Z', actor_id: 'user', is_void: true, account_label: 'Cash', account_type: 'CASH' },
  ],
};

describe('Garage print documents', () => {
  it('escapes customer-supplied text and never renders raw markup', () => {
    expect(escapeHtml('<b>&"\'')).toBe('&lt;b&gt;&amp;&quot;&#39;');
    const html = buildGarageDocument(projection, 'charge', { layout: 'A5' });
    expect(html).not.toContain('<script>alert(1)</script>');
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;');
  });

  it('formats money and date-time values for print', () => {
    expect(formatMoney('1234.5')).toBe('₹1,234.50');
    expect(formatMoney(null)).toBe('—');
    expect(formatMoney('not-a-number')).toBe('—');
    expect(formatDateTime('2026-12-01')).toBe('01-12-2026');
    expect(formatDateTime(null)).toBe('—');
  });

  it('describes the billing state from the charge and the balance due', () => {
    expect(billStatus(null, null)).toEqual({ label: 'NO BILL', tone: 'none' });
    expect(billStatus('100.00', '0.00').label).toBe('PAID');
    expect(billStatus('100.00', '40.00')).toEqual({ label: 'PARTIAL', tone: 'partial' });
    expect(billStatus('100.00', '100.00')).toEqual({ label: 'UNPAID', tone: 'unpaid' });
    expect(billStatus('0.00', '0.00').label).toBe('PAID');
  });

  it('selects the latest live receipt unless a specific one is requested', () => {
    expect(selectReceipt(projection)?.id).toBe('receipt-1');
    expect(selectReceipt(projection, 'receipt-2')).toBeNull();
    expect(selectReceipt({ ...projection, receipts: [] })).toBeNull();
  });

  it('builds a customer bill with the charge, payments and balance due', () => {
    const html = buildGarageDocument(projection, 'charge', { layout: 'A5' });
    expect(html).toContain('VIRMS Garage');
    expect(html).toContain('CUSTOMER BILL');
    expect(html).toContain('BILL-77');
    expect(html).toContain('RCPT-1');
    expect(html).not.toContain('RCPT-VOID');
    expect(html).toContain('Balance Amt');
    expect(html).toContain('gp-badge-partial');
    expect(html).toContain('PARTIAL');
  });

  it('builds a receipt for the chosen receipt with the balance after it', () => {
    const html = buildGarageDocument(projection, 'receipt', { layout: '80mm', receiptId: 'receipt-1' });
    expect(html).toContain('PAYMENT RECEIPT');
    expect(html).toContain('RCPT-1');
    expect(html).toContain('Cash');
    expect(html).toContain('Balance after this receipt');
    expect(html).toContain('₹600.00');
    expect(html).toContain('size: 80mm auto');
  });

  it('keeps the cost sheet internal and free of the customer charge', () => {
    const html = buildGarageDocument(projection, 'cost', { layout: '58mm' });
    expect(html).toContain('JOB COST SHEET');
    expect(html).toContain('VCH-12');
    expect(html).toContain('Engine oil');
    expect(html).toContain('INTERNAL DOCUMENT');
    expect(html).not.toContain('Total charge');
    expect(html).not.toContain('RCPT-1');
    expect(html).toContain('size: 58mm auto');
  });

  it('says so plainly when a receipt has not been recorded', () => {
    const html = buildGarageDocument({ ...projection, receipts: [] }, 'receipt', { layout: 'A5' });
    expect(html).toContain('No payment receipt has been recorded for this job.');
    expect(html).not.toContain('Balance after this receipt');
  });

  it('offers only the three customer-safe documents and paper sizes', () => {
    expect(PRINT_DOCUMENTS.map(row => row.id)).toEqual(['charge', 'receipt', 'cost']);
    expect(PRINT_LAYOUTS.map(row => row.id)).toEqual(['A5', 'A4', '80mm', '58mm']);
  });

  it('defaults A5 to landscape with Jeep logo, Outfit font, Amount in Words, and Office work summary', () => {
    const customerHtml = buildGarageDocument(
      { ...projection, work_summary: { vehicle_id: projection.vehicle_id, worker_count: 3, work_days: 2, worker_days: 5 } },
      'charge',
      { layout: 'A5', copy: 'customer' },
    );
    expect(customerHtml).toContain('size: A5 landscape');
    expect(customerHtml).toContain('receipt-jeep.png');
    expect(customerHtml).toContain('One Thousand Only');
    expect(customerHtml).not.toContain('Vehicle Work Summary');
    expect(customerHtml).not.toContain('Profit (Charge − Cost)');

    const officeHtml = buildGarageDocument(
      { ...projection, work_summary: { vehicle_id: projection.vehicle_id, worker_count: 3, work_days: 2, worker_days: 5 } },
      'charge',
      { layout: 'A4', copy: 'office' },
    );
    expect(officeHtml).toContain('size: A4 landscape');
    expect(officeHtml).toContain('Vehicle Work Summary');
    expect(officeHtml).toContain('Workers');
    expect(officeHtml).toContain('Work Days');
    expect(officeHtml).toContain('Profit (Charge − Cost)');
    expect(officeHtml).toContain('₹750.00');
  });

  it('builds Customer Copy strictly at retail price and Office Copy with both purchase and retail prices', () => {
    const invProjection: GaragePrintData = {
      ...projection,
      costs: [
        {
          id: 'cost-inv-1',
          version: 0,
          description: 'Brake Pad',
          amount: '2700.00',
          paid: '1000.00',
          refunded: '0.00',
          payable: '1700.00',
          reference: 'VCH-INV-1',
          actor_id: 'user',
          created_at: '2026-12-01T10:20:00Z',
          inventory_product_id: 'prod-1',
          inventory_product_name: 'Brake Pad',
          inventory_quantity: '2.00',
          inventory_price_type: 'PURCHASE',
          inventory_unit_price: '1200.00',
          inventory_purchase_unit_price: '1200.00',
          inventory_retail_unit_price: '1800.00',
          fitting_charge: '300.00',
        },
      ],
      customer_cost_total: '2700.00',
    };

    const customerHtml = buildGarageDocument(invProjection, 'charge', { layout: 'A5', copy: 'customer' });
    expect(customerHtml).toContain('CUSTOMER BILL');
    expect(customerHtml).toContain('Brake Pad');
    expect(customerHtml).toContain('₹1,800.00');
    expect(customerHtml).toContain('₹3,600.00');
    expect(customerHtml).toContain('₹300.00');
    expect(customerHtml).not.toContain('1,200.00');
    expect(customerHtml).not.toContain('2,400.00');
    expect(customerHtml).not.toContain('2,700.00');
    expect(customerHtml).not.toContain('INTERNAL DOCUMENT');
    expect(customerHtml).not.toContain('Supplier payable');

    const officeHtml = buildGarageDocument(invProjection, 'charge', { layout: 'A5', copy: 'office' });
    expect(officeHtml).toContain('INTERNAL OFFICE COPY');
    expect(officeHtml).toContain('INTERNAL DOCUMENT');
    expect(officeHtml).toContain('₹2,400.00');
    expect(officeHtml).toContain('₹3,600.00');
    expect(officeHtml).toContain('₹300.00');
    expect(officeHtml).toContain('₹1,000.00 / ₹1,700.00');
    expect(officeHtml).toContain('₹2,700.00');
  });

  it('prints through a hidden iframe so the app shell is never printed', () => {
    vi.useFakeTimers();
    const write = vi.fn();
    const close = vi.fn();
    const print = vi.fn();
    const remove = vi.fn();
    const frame = {
      setAttribute: vi.fn(),
      style: { cssText: '' },
      contentDocument: { open: vi.fn(), write, close, readyState: 'complete' },
      contentWindow: { focus: vi.fn(), print },
      remove,
      addEventListener: vi.fn(),
    };
    const created = vi.spyOn(document, 'createElement').mockReturnValue(frame as unknown as HTMLElement);
    const appended = vi.spyOn(document.body, 'appendChild').mockImplementation(() => frame as unknown as Node);
    printHtml('<html><body>document</body></html>');
    expect(created).toHaveBeenCalledWith('iframe');
    expect(frame.setAttribute).toHaveBeenCalledWith('aria-hidden', 'true');
    expect(write).toHaveBeenCalledWith('<html><body>document</body></html>');
    expect(close).toHaveBeenCalled();
    expect(print).toHaveBeenCalled();
    expect(appended).toHaveBeenCalledWith(frame);
    // Must stay mounted after print() starts so async Print Preview / Save-as-PDF dialogs don't abort.
    vi.advanceTimersByTime(1000);
    expect(remove).not.toHaveBeenCalled();
    vi.runAllTimers();
    expect(remove).toHaveBeenCalled();
    vi.useRealTimers();
    created.mockRestore();
    appended.mockRestore();
  });

  it('removes the hidden print iframe immediately once afterprint fires', () => {
    vi.useFakeTimers();
    let afterPrintHandler: (() => void) | null = null;
    const remove = vi.fn();
    const frame = {
      setAttribute: vi.fn(),
      style: { cssText: '' },
      contentDocument: { open: vi.fn(), write: vi.fn(), close: vi.fn(), readyState: 'complete' },
      contentWindow: {
        focus: vi.fn(),
        print: vi.fn(),
        addEventListener: vi.fn((event: string, cb: () => void) => {
          if (event === 'afterprint') afterPrintHandler = cb;
        }),
      },
      remove,
      addEventListener: vi.fn(),
    };
    const created = vi.spyOn(document, 'createElement').mockReturnValue(frame as unknown as HTMLElement);
    const appended = vi.spyOn(document.body, 'appendChild').mockImplementation(() => frame as unknown as Node);
    printHtml('<html><body>afterprint test</body></html>');
    expect(remove).not.toHaveBeenCalled();
    expect(afterPrintHandler).not.toBeNull();
    afterPrintHandler!();
    expect(remove).toHaveBeenCalledTimes(1);
    vi.runAllTimers();
    expect(remove).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
    created.mockRestore();
    appended.mockRestore();
  });

  it('omits branch header for overall company bills and renders it when specified', () => {
    const overallSheet = buildGarageDocument(projection, 'charge', { layout: 'A5', copy: 'customer', branchHeader: null });
    expect(overallSheet).not.toContain('<p class="gs-company-branch">');
    expect(overallSheet).not.toContain('Central Branch');

    const branchSheet = buildGarageDocument(projection, 'charge', { layout: 'A5', copy: 'customer', branchHeader: 'Pandikkad Branch' });
    expect(branchSheet).toContain('<p class="gs-company-branch">Pandikkad Branch</p>');

    const overallThermal = buildGarageDocument(projection, 'charge', { layout: '80mm', copy: 'customer', branchHeader: '' });
    expect(overallThermal).not.toContain('<p class="gp-branch">');
    expect(overallThermal).not.toContain('Central Branch');

    const branchThermal = buildGarageDocument(projection, 'charge', { layout: '80mm', copy: 'customer', branchHeader: 'Panthalloor' });
    expect(branchThermal).toContain('<p class="gp-branch">Panthalloor</p>');
  });
});
