import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { GarageStockCosts } from '../GarageStockCosts';
import { garageApi } from '../../../api/garageApi';
import { phase5Api } from '../../../api/phase5Api';

vi.mock('../../../api/garageApi', () => ({ garageApi: { stockCosts: vi.fn(), createStockCost: vi.fn(), linkStockCost: vi.fn() } }));
vi.mock('../../../api/phase5Api', () => ({ phase5Api: { expenses: vi.fn(), investors: vi.fn(), vehicleFinancialPosition: vi.fn() } }));
vi.mock('../../../api/inventoryQueries', () => ({
  useInventoryProducts: vi.fn(() => ({
    data: {
      results: [
        {
          id: '11111111-1111-4111-8111-111111111111',
          name: 'Oil Filter',
          sku: 'OF-1',
          unit: 'pcs',
          purchase_price: '250.00',
          retail_price: '400.00',
          default_fitting_charge: '50.00',
          stock_qty: '10.00',
        },
      ],
    },
    isLoading: false,
    isError: false,
  })),
}));

const job = { id: 'job', vehicle_id: 'vehicle', branch_id: 'branch', status: 'OPEN', context: 'STOCK' };
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(garageApi.stockCosts).mockResolvedValue({ count: 0, previous: null, next: null, results: [] });
  vi.mocked(phase5Api.expenses).mockResolvedValue({ count: 1, previous: null, next: null, running_capital_total: '50.00', results: [{ id: 'expense', description: 'Repair', amount: '50.00' }] } as never);
  vi.mocked(phase5Api.vehicleFinancialPosition).mockResolvedValue({ investor_id: null } as never);
  vi.mocked(phase5Api.investors).mockResolvedValue({ count: 0, previous: null, next: null, results: [] } as never);
});
const renderView = (props?: { canChooseInvestor?: boolean; customJob?: Record<string, unknown> }) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
    <GarageStockCosts companyId="company" userId="user" job={(props?.customJob ?? job) as never} canWrite canChooseInvestor={props?.canChooseInvestor ?? false} onBusyChange={() => {}} />
  </QueryClientProvider>,
);

describe('Stock job costs', () => {
  it('links an existing Vehicle Expense without creating another expense', async () => {
    vi.mocked(garageApi.linkStockCost).mockResolvedValue({ id: 'link' } as never);
    renderView();
    fireEvent.click(screen.getByRole('button', { name: 'Link existing expense' }));
    await screen.findByRole('option', { name: 'Repair · ₹50.00' });
    fireEvent.change(screen.getByLabelText('Vehicle expense'), { target: { value: 'expense' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(garageApi.linkStockCost).toHaveBeenCalledWith('company', 'user', 'job', 'expense'));
    expect(garageApi.createStockCost).not.toHaveBeenCalled();
  });
  it('retains the new cost if the backend rejects it', async () => {
    vi.mocked(garageApi.createStockCost).mockRejectedValue(new Error('Investor required'));
    renderView();
    fireEvent.click(screen.getByRole('button', { name: 'Add vehicle cost' }));
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '100' } });
    fireEvent.change(screen.getByLabelText('Description (optional)'), { target: { value: 'Repair' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Investor required');
    expect(screen.getByLabelText('Description (optional)')).toHaveValue('Repair');
  });

  it('auto-detects and locks the existing Investor on an Investor-funded vehicle', async () => {
    const invId = '22222222-2222-4222-8222-222222222222';
    vi.mocked(phase5Api.vehicleFinancialPosition).mockResolvedValue({
      investor_id: invId,
      investor_responsibility: { status: 'ACTIVE', investor_id: invId, investor_name: 'Nila' },
    } as never);
    vi.mocked(phase5Api.investors).mockResolvedValue({
      count: 1, previous: null, next: null,
      results: [{ id: invId, company_id: 'company', name: 'Nila', is_active: true }],
    } as never);
    vi.mocked(garageApi.createStockCost).mockResolvedValue({ id: 'cost-1' } as never);

    renderView({ canChooseInvestor: true });
    fireEvent.click(screen.getByRole('button', { name: 'Add vehicle cost' }));
    const select = await screen.findByLabelText('Investor, if applicable');
    await waitFor(() => expect(select).toBeDisabled());
    expect(select).toHaveValue(invId);
    expect(screen.getByText(/Locked to Vehicle's Investor/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '300' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(garageApi.createStockCost).toHaveBeenCalledWith('company', 'user', 'job', {
      amount: '300',
      description: '',
      investor_id: invId,
    }));
  });

  it('shows Branch Accountant restriction notice on an Investor-funded vehicle and renders enriched cost statuses', async () => {
    const invId = '22222222-2222-4222-8222-222222222222';
    vi.mocked(garageApi.stockCosts).mockResolvedValue({
      count: 1, previous: null, next: null,
      results: [{
        id: 'c1', expense_id: 'e1', amount: '1200.00', description: 'Clutch kit',
        investor_id: invId, investor_name: 'Nila', investor_fund_amount: '1200.00',
        running_capital_amount: '0.00', paid_amount: '400.00', refunded_amount: '0.00',
        payable: '800.00', created_at: '2026-11-19T00:00:00Z',
      }],
    });
    vi.mocked(phase5Api.vehicleFinancialPosition).mockResolvedValue({
      investor_id: invId,
      investor_responsibility: { status: 'ACTIVE', investor_id: invId, investor_name: 'Nila' },
    } as never);

    renderView({ canChooseInvestor: false });
    expect(await screen.findByText(/Payable ₹800\.00/)).toBeInTheDocument();
    expect(screen.getByText(/Investor: Nila/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Add vehicle cost' }));
    expect(await screen.findByText(/requires a Company-level Accountant/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('closes open create or link forms when the Job transitions from OPEN to COMPLETED', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    const renderWithJob = (status: 'OPEN' | 'COMPLETED') => (
      <QueryClientProvider client={client}>
        <GarageStockCosts companyId="company" userId="user" job={{ ...job, status } as never} canWrite canChooseInvestor={false} onBusyChange={() => {}} />
      </QueryClientProvider>
    );
    const view = render(renderWithJob('OPEN'));
    fireEvent.click(screen.getByRole('button', { name: 'Add vehicle cost' }));
    expect(screen.getByRole('heading', { name: 'New vehicle cost' })).toBeInTheDocument();
    view.rerender(renderWithJob('COMPLETED'));
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'New vehicle cost' })).not.toBeInTheDocument());
  });
});
