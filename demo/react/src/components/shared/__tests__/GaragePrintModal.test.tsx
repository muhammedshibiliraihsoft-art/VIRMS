import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { GaragePrintModal } from '../GaragePrintModal';
import { garageApi } from '../../../api/garageApi';
import type { GaragePrintData } from '../../../api/garageApi';

vi.mock('../../../api/garageApi', () => ({ garageApi: { printJob: vi.fn() } }));

const id = '11111111-1111-4111-8111-111111111111';
const projection: GaragePrintData = {
  id,
  vehicle_id: id,
  branch_id: id,
  vehicle_registration: 'KL01AB1234',
  vehicle_model: 'Swift',
  branch_name: 'Central Branch',
  context: 'EXTERNAL_CUSTOMER',
  contact_name: 'Rahul',
  contact_phone: '',
  status: 'OPEN',
  status_version: 0,
  created_at: '2026-12-01T10:15:00Z',
  company_name: 'VIRMS Garage',
  customer_charge: '1000.00',
  charge_version: 1,
  received: '1000.00',
  outstanding: '0.00',
  customer_cost_total: '0.00',
  charges: [{ id: 'charge-1', version: 1, amount: '1000.00', reason: '', reference: 'BILL-77', actor_id: 'user', created_at: '2026-12-01T10:15:00Z' }],
  costs: [],
  receipts: [{ id: 'receipt-1', event_id: 'event-1', amount: '1000.00', reference: 'RCPT-1', effective_at: '2026-12-01T11:00:00Z', actor_id: 'user', is_void: false, account_label: 'Cash', account_type: 'CASH' }],
};

const renderModal = (element: React.ReactElement) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{element}</QueryClientProvider>);
};

beforeEach(() => vi.clearAllMocks());

describe('Garage print modal', () => {
  it('previews the document and switches paper size without changing the record', () => {
    renderModal(<GaragePrintModal data={projection} document="charge" onClose={() => {}} />);
    expect(screen.getByRole('dialog', { name: 'Customer Bill / Charge' })).toBeInTheDocument();
    const frame = screen.getByTitle('Print preview') as HTMLIFrameElement;
    expect(frame.getAttribute('srcdoc')).toContain('CUSTOMER BILL');
    expect(screen.getByRole('button', { name: 'A5 sheet' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: '80mm thermal' }));
    expect(screen.getByRole('button', { name: '80mm thermal' })).toHaveAttribute('aria-pressed', 'true');
    expect((screen.getByTitle('Print preview') as HTMLIFrameElement).getAttribute('srcdoc')).toContain('size: 80mm auto');
    expect(garageApi.printJob).not.toHaveBeenCalled();
  });

  it('blocks the receipt document when no receipt has been recorded', () => {
    renderModal(<GaragePrintModal data={{ ...projection, receipts: [] }} document="receipt" onClose={() => {}} />);
    expect(screen.getByRole('alert')).toHaveTextContent('No recorded receipt can be printed for this job.');
    expect(screen.getByRole('button', { name: 'Print' })).toBeDisabled();
  });

  it('loads the read-only projection from the Company API', async () => {
    vi.mocked(garageApi.printJob).mockResolvedValue(projection);
    renderModal(<GaragePrintModal companyId="company" jobId="job" document="cost" onClose={() => {}} />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading the document…');
    expect(await screen.findByTitle('Print preview')).toBeInTheDocument();
    expect(garageApi.printJob).toHaveBeenCalledWith('company', 'job', expect.anything());
    expect(screen.getByRole('dialog', { name: 'Job Cost Sheet (internal)' })).toBeInTheDocument();
  });

  it('reports a failed projection instead of printing an empty page', async () => {
    vi.mocked(garageApi.printJob).mockRejectedValue(new Error('The Job is not a customer Job.'));
    renderModal(<GaragePrintModal companyId="company" jobId="job" document="charge" onClose={() => {}} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('The Job is not a customer Job.');
    expect(screen.queryByTitle('Print preview')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Print' })).toBeDisabled();
  });

  it('closes from the Cancel button', async () => {
    const onClose = vi.fn();
    renderModal(<GaragePrintModal data={projection} document="charge" onClose={onClose} />);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('switches between Customer Copy and Office / Internal Copy via dropdown', () => {
    const invProjection: GaragePrintData = {
      ...projection,
      costs: [
        {
          id: 'cost-inv-1',
          version: 0,
          description: 'Oil Filter',
          amount: '750.00',
          paid: '0.00',
          refunded: '0.00',
          payable: '750.00',
          reference: 'VCH-INV',
          actor_id: 'user',
          created_at: '2026-12-01T10:20:00Z',
          inventory_product_id: 'prod-1',
          inventory_product_name: 'Oil Filter',
          inventory_quantity: '1.00',
          inventory_price_type: 'PURCHASE',
          inventory_unit_price: '500.00',
          inventory_purchase_unit_price: '500.00',
          inventory_retail_unit_price: '900.00',
          fitting_charge: '250.00',
        },
      ],
      customer_cost_total: '750.00',
    };
    renderModal(
      <GaragePrintModal
        data={invProjection}
        document="charge"
        allowCopySelector
        defaultCopy="customer"
        onClose={() => {}}
      />,
    );
    const select = screen.getByLabelText('Print copy') as HTMLSelectElement;
    expect(select.value).toBe('customer');
    const customerSrcdoc = (screen.getByTitle('Print preview') as HTMLIFrameElement).getAttribute('srcdoc') ?? '';
    expect(customerSrcdoc).toContain('₹900.00');
    expect(customerSrcdoc).not.toContain('₹500.00');
    expect(customerSrcdoc).not.toContain('INTERNAL DOCUMENT');

    fireEvent.change(select, { target: { value: 'office' } });
    expect(select.value).toBe('office');
    const officeSrcdoc = (screen.getByTitle('Print preview') as HTMLIFrameElement).getAttribute('srcdoc') ?? '';
    expect(officeSrcdoc).toContain('INTERNAL DOCUMENT');
    expect(officeSrcdoc).toContain('₹500.00');
    expect(officeSrcdoc).toContain('₹900.00');
  });
});
