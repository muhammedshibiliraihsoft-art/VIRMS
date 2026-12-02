import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { GarageCustomerFinance } from '../GarageCustomerFinance';
import { garageApi } from '../../../api/garageApi';
import { accountingAccounts } from '../../../api/accountingApi';

vi.mock('../../../api/garageApi', () => ({ garageApi: { charge: vi.fn(), customerCost: vi.fn(), customerCosts: vi.fn(), correctCustomerCost: vi.fn(), cancelCustomerCost: vi.fn(), receipt: vi.fn(), charges: vi.fn(), printJob: vi.fn() } }));
vi.mock('../../../api/accountingApi', () => ({ accountingAccounts: vi.fn() }));
const job = { id: 'job', context: 'EXTERNAL_CUSTOMER', status: 'OPEN', charge_version: 1, customer_charge: '100.00', customer_cost_total: '10.00', outstanding: '80.00' };
const newJob = { ...job, charge_version: 0, customer_charge: null, outstanding: null };
const projection = { id: 'job', vehicle_id: 'v', branch_id: 'b', vehicle_registration: 'KL01AB1234', vehicle_model: 'Car', branch_name: 'Central', context: 'EXTERNAL_CUSTOMER', contact_name: 'Customer', contact_phone: '', status: 'OPEN', status_version: 0, created_at: '2026-12-01T00:00:00Z', company_name: 'Garage North', customer_charge: '100.00', charge_version: 1, received: '80.00', outstanding: '20.00', customer_cost_total: '0.00', charges: [], costs: [], receipts: [] };
beforeEach(() => { vi.resetAllMocks(); vi.mocked(accountingAccounts).mockResolvedValue([{ id: 'account', label: 'Cash', account_type: 'CASH', is_active: true }]); vi.mocked(garageApi.customerCosts).mockResolvedValue({ count: 0, previous: null, next: null, results: [] }); vi.mocked(garageApi.charges).mockResolvedValue({ count: 0, previous: null, next: null, results: [] }); vi.mocked(garageApi.printJob).mockResolvedValue(projection as never); });
const renderForm = (accountingEnabled = true) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}><GarageCustomerFinance companyId="company" userId="user" job={job as never} accountingEnabled={accountingEnabled} /></QueryClientProvider>);

describe('Garage customer amounts', () => {
  it('explains that recorded costs do not automatically change the agreed charge', () => {
    renderForm();
    expect(screen.getByText('Recorded costs do not automatically change the customer charge.')).toBeInTheDocument();
  });
  it('does not submit a charge correction using a version refreshed after the form opened', () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    const view = (row: typeof job) => <QueryClientProvider client={client}><GarageCustomerFinance companyId="company" userId="user" job={row as never} accountingEnabled /></QueryClientProvider>;
    const { rerender } = render(view(job));
    fireEvent.click(screen.getByRole('button', { name: 'Correct charge' }));
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '90' } });
    fireEvent.change(screen.getByLabelText('Reason for correction'), { target: { value: 'Correction' } });
    rerender(view({ ...job, charge_version: 2, customer_charge: '120.00' }));
    expect(screen.getByRole('alert')).toHaveTextContent('changed');
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(garageApi.charge).not.toHaveBeenCalled();
  });
  it('records a receipt with its account and reference only after submission', async () => {
    vi.mocked(garageApi.receipt).mockResolvedValue({ id: 'receipt' } as never);
    renderForm();
    fireEvent.click(screen.getByRole('button', { name: 'Record receipt' }));
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '40.00' } });
    const account = await screen.findByLabelText('Cash / Bank account');
    await screen.findByRole('option', { name: 'Cash · CASH' });
    fireEvent.change(account, { target: { value: 'account' } });
    fireEvent.change(screen.getByLabelText('Receipt reference'), { target: { value: 'ref-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(garageApi.receipt).toHaveBeenCalledWith('company', 'user', 'job', { amount: '40.00', account_id: 'account', reference: 'ref-1' }));
    await waitFor(() => expect(screen.queryByLabelText('Receipt reference')).not.toBeInTheDocument());
  });
  it('passes an explicitly selected receipt date to the backend', async () => {
    vi.mocked(garageApi.receipt).mockResolvedValue({ id: 'receipt' } as never);
    renderForm();
    fireEvent.click(screen.getByRole('button', { name: 'Record receipt' }));
    await screen.findByRole('option', { name: 'Cash · CASH' });
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '40' } });
    fireEvent.change(screen.getByLabelText('Cash / Bank account'), { target: { value: 'account' } });
    fireEvent.change(screen.getByLabelText('Receipt reference'), { target: { value: 'ref-2' } });
    fireEvent.change(screen.getByLabelText('Received date and time (optional)'), { target: { value: '2026-10-01T10:30' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(garageApi.receipt).toHaveBeenCalledWith('company', 'user', 'job', { amount: '40', account_id: 'account', reference: 'ref-2', effective_at: new Date('2026-10-01T10:30').toISOString() }));
  });
  it('retains a failed charge correction and does not show receipt when Accounting is off', async () => {
    vi.mocked(garageApi.charge).mockRejectedValue(new Error('Conflict'));
    renderForm(false);
    expect(screen.queryByRole('button', { name: 'Record receipt' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Correct charge' }));
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '90' } });
    fireEvent.change(screen.getByLabelText('Reason for correction'), { target: { value: 'Correction' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Conflict');
    expect(screen.getByLabelText('Amount')).toHaveValue(90);
    expect(garageApi.charge).toHaveBeenCalledWith('company', 'user', 'job', { amount: '90', expected_version: 1, reason: 'Correction' });
  });
  it('submits a cost correction with the displayed version and a reason', async () => {
    const cost = { id: 'cost', description: 'Parts', amount: '50.00', version: 2 };
    vi.mocked(garageApi.customerCosts).mockResolvedValue({ count: 1, previous: null, next: null, results: [cost] } as never);
    vi.mocked(garageApi.correctCustomerCost).mockResolvedValue({ ...cost, amount: '40.00', version: 3 } as never);
    renderForm();
    fireEvent.click(await screen.findByRole('button', { name: 'Correct' }));
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '40' } });
    fireEvent.change(screen.getByLabelText('Reason for correction'), { target: { value: 'Invoice correction' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(garageApi.correctCustomerCost).toHaveBeenCalledWith('company', 'user', 'job', 'cost', { amount: '40', expected_version: 2, reason: 'Invoice correction' }));
  });
  it('requires a voucher when a new charge is first set and does not suggest duplicate references', async () => {
    vi.mocked(garageApi.charges).mockResolvedValue({ count: 0, previous: null, next: null, results: [] } as never);
    vi.mocked(garageApi.customerCosts).mockResolvedValue({ count: 1, previous: null, next: null, results: [{ id: 'cost', description: 'Parts', amount: '10.00', paid: '0.00', refunded: '0.00', payable: '10.00', reference: 'VCH-OLD', version: 0, actor_id: 'user', created_at: '2026-12-01T00:00:00Z' }] } as never);
    vi.mocked(garageApi.charge).mockResolvedValue({ id: 'charge' } as never);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    render(<QueryClientProvider client={client}><GarageCustomerFinance companyId="company" userId="user" job={newJob as never} accountingEnabled /></QueryClientProvider>);
    fireEvent.click(screen.getByRole('button', { name: 'Set charge' }));
    expect(screen.getByLabelText('Voucher / bill number')).toBeRequired();
    expect(document.querySelector('#garage-voucher-references')).toBeNull();
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '100' } });
    fireEvent.change(screen.getByLabelText('Voucher / bill number'), { target: { value: 'BILL-9' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(garageApi.charge).toHaveBeenCalledWith('company', 'user', 'job', { amount: '100', expected_version: 0, reason: '', reference: 'BILL-9' }));
  });
  it('sends the cost voucher with a new customer cost', async () => {
    vi.mocked(garageApi.customerCost).mockResolvedValue({ id: 'cost' } as never);
    renderForm();
    fireEvent.click(screen.getByRole('button', { name: 'Add cost' }));
    expect(screen.getByLabelText('Voucher / bill number')).toBeRequired();
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '250' } });
    fireEvent.change(screen.getByLabelText('Description (optional)'), { target: { value: 'Paint' } });
    fireEvent.change(screen.getByLabelText('Voucher / bill number'), { target: { value: 'VCH-7' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(garageApi.customerCost).toHaveBeenCalledWith('company', 'user', 'job', { amount: '250', description: 'Paint', reference: 'VCH-7' }));
  });
  it('asks how to handle an unpaid bill before printing a charge', async () => {
    renderForm();
    fireEvent.click(screen.getByRole('button', { name: 'Print ▾' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Customer bill / charge' }));
    const prompt = await screen.findByRole('dialog', { name: 'Bill is not fully paid' });
    expect(prompt).toHaveTextContent('Outstanding ₹80.00');
    fireEvent.click(screen.getByRole('button', { name: 'Print bill only (unpaid)' }));
    expect(await screen.findByRole('dialog', { name: 'Customer Bill / Charge' })).toBeInTheDocument();
  });
  it('opens the receipt document right after Save & print', async () => {
    vi.mocked(garageApi.receipt).mockResolvedValue({ id: 'receipt-1', reference: 'RCPT-1' } as never);
    vi.mocked(garageApi.printJob).mockResolvedValue({ ...projection, charges: [{ id: 'charge', version: 1, amount: '100.00', reason: '', reference: 'BILL-1', actor_id: 'user', created_at: '2026-12-01T00:00:00Z' }], receipts: [{ id: 'receipt-1', event_id: 'event', amount: '40.00', reference: 'RCPT-1', effective_at: '2026-12-01T00:00:00Z', actor_id: 'user', is_void: false, account_label: 'Cash' }] } as never);
    renderForm();
    fireEvent.click(screen.getByRole('button', { name: 'Record receipt' }));
    await screen.findByRole('option', { name: 'Cash · CASH' });
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '40.00' } });
    fireEvent.change(screen.getByLabelText('Cash / Bank account'), { target: { value: 'account' } });
    fireEvent.change(screen.getByLabelText('Receipt reference'), { target: { value: 'RCPT-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save & print' }));
    await waitFor(() => expect(garageApi.receipt).toHaveBeenCalled());
    expect(await screen.findByRole('dialog', { name: 'Payment Receipt' })).toBeInTheDocument();
  });
  it('cancels an unpaid customer cost with a trimmed reason', async () => {
    vi.mocked(garageApi.customerCosts).mockResolvedValue({ count: 1, previous: null, next: null, results: [{ id: 'cost-1', description: 'Oil filter', amount: '50.00', paid: '0.00', refunded: '0.00', payable: '50.00', reference: 'VCH-5', version: 1, actor_id: 'user', created_at: '2026-12-01T00:00:00Z' }] } as never);
    vi.mocked(garageApi.cancelCustomerCost).mockResolvedValue({ id: 'cost-1', is_cancelled: true } as never);
    renderForm();
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel cost' }));
    fireEvent.change(screen.getByLabelText('Reason for cancellation'), { target: { value: '  Entered on wrong job  ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Confirm cancel' }));
    await waitFor(() => expect(garageApi.cancelCustomerCost).toHaveBeenCalledWith('company', 'user', 'job', 'cost-1', { reason: 'Entered on wrong job' }));
  });
});
