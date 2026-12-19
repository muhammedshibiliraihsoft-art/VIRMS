import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { garageApi } from '../../../api/garageApi';
import type { VehicleRegisterRow } from '../../../api/phase5Api';
import { CustomerVehicleWorkspaceModal } from '../CustomerVehicleWorkspaceModal';

vi.mock('../../../api/garageApi', () => ({
  garageApi: {
    jobs: vi.fn(),
    customerCosts: vi.fn(),
    receipts: vi.fn(),
    receipt: vi.fn(),
    payCustomerCost: vi.fn(),
  },
}));

vi.mock('../../../api/accountingApi', () => ({
  accountingAccounts: vi.fn().mockResolvedValue([
    { id: 'cash', label: 'Till', account_type: 'CASH', is_active: true },
  ]),
  accountingCategories: vi.fn().mockResolvedValue([]),
}));

vi.mock('../../../api/inventoryQueries', () => ({
  useInventoryProducts: () => ({ data: { results: [] } }),
}));

const vehicle = {
  id: 'vehicle', branch_id: 'branch', registration: 'KL01AB1234', model: 'Car',
} as VehicleRegisterRow;

function renderWorkspace({ canWrite = true, accountingModuleOn = true, garageModuleOn = false } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <CustomerVehicleWorkspaceModal
        companyId="company"
        userId="user"
        vehicle={vehicle}
        canWrite={canWrite}
        canManageCategories={false}
        garageModuleOn={garageModuleOn}
        accountingModuleOn={accountingModuleOn}
        onClose={() => {}}
        onRefreshRegister={async () => {}}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(garageApi.jobs).mockResolvedValue({
    count: 1, next: null, previous: null,
    results: [{
      id: 'job', vehicle_id: vehicle.id, context: 'EXTERNAL_CUSTOMER', status: 'COMPLETED',
      contact_name: 'Fixture Customer', customer_charge: '500.00', outstanding: '400.00',
    }],
  } as Awaited<ReturnType<typeof garageApi.jobs>>);
  vi.mocked(garageApi.customerCosts).mockResolvedValue({
    count: 1, next: null, previous: null,
    results: [{
      id: 'cost', description: 'Replacement part', amount: '100.00',
      payable: '75.00', paid: '25.00', refunded: '0.00',
    }],
  } as Awaited<ReturnType<typeof garageApi.customerCosts>>);
  vi.mocked(garageApi.receipts).mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
});

describe('Customer Vehicles settlement', () => {
  it('collects an existing customer balance when Garage is OFF and Accounting is ON', async () => {
    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByRole('button', { name: 'Add Receipt' }));
    await user.selectOptions(await screen.findByLabelText(/Cash \/ Bank account/), 'cash');
    await user.type(screen.getByLabelText(/Receipt reference/), 'RECEIPT-001');
    await user.click(screen.getByRole('button', { name: 'Confirm & Save' }));

    await waitFor(() => expect(garageApi.receipt).toHaveBeenCalledWith(
      'company', 'user', 'job',
      expect.objectContaining({ account_id: 'cash', amount: '400.00', reference: 'RECEIPT-001' }),
    ));
    expect(screen.queryByRole('button', { name: 'Add expense' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Set Charge' })).not.toBeInTheDocument();
  });

  it('pays an existing cost without reopening the job or enabling Garage', async () => {
    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByRole('button', { name: /^Pay$/ }));
    await user.selectOptions(await screen.findByLabelText(/Cash \/ Bank account/), 'cash');
    await user.click(screen.getByRole('button', { name: 'Confirm & Save' }));

    await waitFor(() => expect(garageApi.payCustomerCost).toHaveBeenCalledWith(
      'company', 'user', 'job', 'cost',
      expect.objectContaining({ account_id: 'cash', amount: '75.00' }),
    ));
    expect(screen.queryByRole('button', { name: 'Refund' })).not.toBeInTheDocument();
  });

  it.each([
    { canWrite: false, accountingModuleOn: true },
    { canWrite: true, accountingModuleOn: false },
  ])('hides settlement without both write access and Accounting ON (%j)', async (options) => {
    renderWorkspace({ ...options, garageModuleOn: true });

    expect(await screen.findByText('Replacement part')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add Receipt' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Pay$/ })).not.toBeInTheDocument();
  });
});
