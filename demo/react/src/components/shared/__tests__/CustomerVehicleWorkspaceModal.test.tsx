import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CustomerVehicleWorkspaceModal } from '../CustomerVehicleWorkspaceModal';
import { garageApi } from '../../../api/garageApi';
import { accountingAccounts, accountingCategories } from '../../../api/accountingApi';

vi.mock('../../../api/garageApi', () => ({
  garageApi: {
    jobs: vi.fn(),
    customerCosts: vi.fn(),
    receipts: vi.fn(),
  },
}));
vi.mock('../../../api/accountingApi', () => ({
  accountingAccounts: vi.fn(),
  accountingCategories: vi.fn(),
}));
vi.mock('../../../api/inventoryQueries', () => ({
  useInventoryProducts: () => ({ data: undefined, isLoading: false }),
}));

const mockedGarage = vi.mocked(garageApi);
const companyId = '11111111-1111-4111-8111-111111111111';
const branchId = '22222222-2222-4222-8222-222222222222';
const userId = '33333333-3333-4333-8333-333333333333';
const vehicleId = '44444444-4444-4444-8444-444444444444';
const jobId = '55555555-5555-4555-8555-555555555555';

const sampleVehicle = {
  id: vehicleId,
  company_id: companyId,
  branch_id: branchId,
  branch_name: 'Central',
  registration: 'KL11W4T1',
  model: 'Swift',
  status: 'IN_WORK',
  image_url: null,
  is_active: true,
  has_purchase: false,
  purchase_cost: '0.00',
  expenses_total: '0.00',
  total_cost: '0.00',
  sale_price: null,
  collected_amount: '0.00',
  pending_receivable: '0.00',
  gross_profit: '0.00',
  net_profit: '0.00',
  is_handed_over: false,
  days_to_handover: null,
  investor_id: null,
  investor_name: null,
  investor_fund_amount: '0.00',
  running_capital_amount: '0.00',
  open_garage_jobs: 1,
  completed_garage_jobs: 0,
  created_at: '2026-12-01T00:00:00Z',
} as never;

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(accountingAccounts).mockResolvedValue([
    { id: 'acc-1', label: 'Cash', account_type: 'CASH', is_active: true },
  ]);
  vi.mocked(accountingCategories).mockResolvedValue([]);
  mockedGarage.receipts.mockResolvedValue({ count: 0, previous: null, next: null, results: [] });
  mockedGarage.jobs.mockResolvedValue({
    count: 1,
    previous: null,
    next: null,
    results: [
      {
        id: jobId,
        company_id: companyId,
        branch_id: branchId,
        branch_name: 'Central',
        vehicle_id: vehicleId,
        vehicle_registration: 'KL11W4T1',
        context: 'EXTERNAL_CUSTOMER',
        status: 'OPEN',
        contact_name: 'Customer One',
        contact_phone: '9999999999',
        billed: '1000.00',
        received: '0.00',
        outstanding: '1000.00',
        direct_cost_total: '500.00',
        direct_cost_paid: '0.00',
        direct_cost_payable: '500.00',
        version: 0,
        charge_version: 0,
        created_at: '2026-12-01T00:00:00Z',
      } as never,
    ],
  });
  mockedGarage.customerCosts.mockResolvedValue({
    count: 2,
    previous: null,
    next: null,
    results: [
      {
        id: 'cost-unpaid',
        actor_id: userId,
        description: 'Unpaid Part',
        reference: 'VCH-UNPAID',
        version: 0,
        amount: '500.00',
        original_amount: '500.00',
        paid: '0.00',
        refunded: '0.00',
        payable: '500.00',
        is_cancelled: false,
        stock_returned: false,
        created_at: '2026-12-01T00:00:00Z',
      } as never,
      {
        id: 'cost-returned',
        actor_id: userId,
        description: 'Returned Part',
        reference: 'VCH-RET',
        version: 0,
        amount: '0.00',
        original_amount: '400.00',
        paid: '400.00',
        refunded: '400.00',
        payable: '0.00',
        is_cancelled: false,
        stock_returned: true,
        created_at: '2026-12-01T00:00:00Z',
      } as never,
    ],
  });
});

describe('CustomerVehicleWorkspaceModal', () => {
  it('shows Refund when netPaid == 0 and hides actions when stock_returned is true', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <CustomerVehicleWorkspaceModal
          companyId={companyId}
          userId={userId}
          vehicle={sampleVehicle}
          garageModuleOn={true}
          accountingModuleOn={true}
          canWrite={true}
          canManageCategories={true}
          onClose={() => {}}
          onRefreshRegister={async () => {}}
        />
      </QueryClientProvider>,
    );

    const unpaidCell = await screen.findByText('Unpaid Part');
    const unpaidRow = unpaidCell.closest('tr')!;
    expect(within(unpaidRow).getByRole('button', { name: 'Refund' })).toBeTruthy();
    expect(within(unpaidRow).getByRole('button', { name: 'Pay' })).toBeTruthy();

    const returnedCell = await screen.findByText('Returned Part');
    const returnedRow = returnedCell.closest('tr')!;
    expect(within(returnedRow).getByText('STOCK RETURNED')).toBeTruthy();
    expect(within(returnedRow).queryByRole('button', { name: 'Pay' })).toBeNull();
    expect(within(returnedRow).queryByRole('button', { name: 'Refund' })).toBeNull();
    expect(within(returnedRow).queryByRole('button', { name: 'Correct' })).toBeNull();
  });

  it('highlights Set Charge in red for unbilled job, blocks Mark Completed, and clears highlight on click', async () => {
    const targetJobId = '66666666-6666-4666-8666-666666666666';
    mockedGarage.jobs.mockResolvedValue({
      count: 2,
      previous: null,
      next: null,
      results: [
        {
          id: jobId,
          company_id: companyId,
          branch_id: branchId,
          branch_name: 'Central',
          vehicle_id: vehicleId,
          vehicle_registration: 'KL11W4T1',
          context: 'EXTERNAL_CUSTOMER',
          status: 'OPEN',
          contact_name: 'Older Job',
          contact_phone: '8888888888',
          customer_charge: '1000.00',
          received: '1000.00',
          outstanding: '0.00',
          customer_cost_total: '500.00',
          status_version: 0,
          charge_version: 1,
          created_at: '2026-12-01T00:00:00Z',
        } as never,
        {
          id: targetJobId,
          company_id: companyId,
          branch_id: branchId,
          branch_name: 'Central',
          vehicle_id: vehicleId,
          vehicle_registration: 'KL11W4T1',
          context: 'EXTERNAL_CUSTOMER',
          status: 'OPEN',
          contact_name: 'Unbilled Customer',
          contact_phone: '9999999999',
          customer_charge: null,
          received: '0.00',
          outstanding: null,
          customer_cost_total: '500.00',
          status_version: 0,
          charge_version: 0,
          created_at: '2026-12-02T00:00:00Z',
        } as never,
      ],
    });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <CustomerVehicleWorkspaceModal
          companyId={companyId}
          userId={userId}
          vehicle={sampleVehicle}
          garageModuleOn={true}
          accountingModuleOn={true}
          canWrite={true}
          canManageCategories={true}
          initialJobId={targetJobId}
          highlightAction="set_charge"
          onClose={() => {}}
          onRefreshRegister={async () => {}}
        />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/Customer: Unbilled Customer/)).toBeInTheDocument();
    expect(screen.getByText(/Bill charge is not set yet/)).toBeInTheDocument();
    const setChargeBtn = screen.getByRole('button', { name: 'Set Charge' });
    expect(setChargeBtn).toHaveAttribute('data-highlighted-action', 'true');
    expect(screen.getByRole('button', { name: 'Mark Completed' })).toBeDisabled();

    fireEvent.click(setChargeBtn);
    expect(setChargeBtn).not.toHaveAttribute('data-highlighted-action');
  });

  it('highlights Add Receipt in red when unpaid and blocks Mark Completed, while allowing 0-cost job completion', async () => {
    mockedGarage.jobs.mockResolvedValue({
      count: 1,
      previous: null,
      next: null,
      results: [
        {
          id: jobId,
          company_id: companyId,
          branch_id: branchId,
          branch_name: 'Central',
          vehicle_id: vehicleId,
          vehicle_registration: 'KL11W4T1',
          context: 'EXTERNAL_CUSTOMER',
          status: 'OPEN',
          contact_name: 'Unpaid Customer',
          contact_phone: '9999999999',
          customer_charge: '1000.00',
          received: '200.00',
          outstanding: '800.00',
          customer_cost_total: '500.00',
          status_version: 0,
          charge_version: 1,
          created_at: '2026-12-01T00:00:00Z',
        } as never,
      ],
    });
    const qc1 = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { unmount } = render(
      <QueryClientProvider client={qc1}>
        <CustomerVehicleWorkspaceModal
          companyId={companyId}
          userId={userId}
          vehicle={sampleVehicle}
          garageModuleOn={true}
          accountingModuleOn={true}
          canWrite={true}
          canManageCategories={true}
          highlightAction="add_receipt"
          onClose={() => {}}
          onRefreshRegister={async () => {}}
        />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/Customer bill has an unpaid balance/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add Receipt' })).toHaveAttribute('data-highlighted-action', 'true');
    expect(screen.getByRole('button', { name: 'Mark Completed' })).toBeDisabled();
    unmount();

    // 0-cost no-bill inspection job -> Mark Completed stays enabled
    mockedGarage.customerCosts.mockResolvedValue({ count: 0, previous: null, next: null, results: [] });
    mockedGarage.jobs.mockResolvedValue({
      count: 1,
      previous: null,
      next: null,
      results: [
        {
          id: jobId,
          company_id: companyId,
          branch_id: branchId,
          branch_name: 'Central',
          vehicle_id: vehicleId,
          vehicle_registration: 'KL11W4T1',
          context: 'EXTERNAL_CUSTOMER',
          status: 'OPEN',
          contact_name: 'Inspection Customer',
          contact_phone: '7777777777',
          customer_charge: null,
          received: '0.00',
          outstanding: null,
          customer_cost_total: '0.00',
          status_version: 0,
          charge_version: 0,
          created_at: '2026-12-01T00:00:00Z',
        } as never,
      ],
    });
    const qc2 = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc2}>
        <CustomerVehicleWorkspaceModal
          companyId={companyId}
          userId={userId}
          vehicle={sampleVehicle}
          garageModuleOn={true}
          accountingModuleOn={true}
          canWrite={true}
          canManageCategories={true}
          onClose={() => {}}
          onRefreshRegister={async () => {}}
        />
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/Customer: Inspection Customer/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Mark Completed' })).not.toBeDisabled();
  });
});
