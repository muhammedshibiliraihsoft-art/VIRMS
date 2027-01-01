import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SupplierCreditPanel } from '../SupplierCreditPanel';
import { LabourWorkspace } from '../LabourWorkspace';
import { inventoryApi } from '../../../api/inventoryApi';
import { garageApi } from '../../../api/garageApi';
import { accountingAccounts } from '../../../api/accountingApi';

vi.mock('../../../auth/AuthContext', () => ({
  useAuth: () => ({
    status: 'authenticated',
    user: { id: 'user' },
    currentCompany: { id: 'company', roles: ['accountant'] },
  }),
}));
vi.mock('../../../api/queries', () => ({
  hasCompanyBranchReadRole: () => true,
  useCompanyModuleStates: () => ({
    isSuccess: true,
    data: {
      modules: [
        { code: 'labour', state: 'enabled' },
        { code: 'accounting', state: 'enabled' },
      ],
    },
  }),
}));
vi.mock('../../../api/authApi', () => ({
  authApi: {
    branches: vi.fn().mockResolvedValue({
      previous: null,
      next: null,
      results: [{ id: 'branch', name: 'Central' }],
    }),
  },
}));
vi.mock('../../../api/accountingApi', () => ({
  accountingAccounts: vi.fn().mockResolvedValue([]),
}));
vi.mock('../../../api/garageApi', () => ({
  garageApi: {
    people: vi.fn(),
    payments: vi.fn(),
    createPerson: vi.fn(),
    updatePerson: vi.fn(),
    setPersonStatus: vi.fn(),
    deletePerson: vi.fn(),
    payPerson: vi.fn(),
  },
}));
vi.mock('../../../api/inventoryApi', () => ({
  inventoryApi: {
    listSuppliers: vi.fn(),
    createSupplier: vi.fn(),
    updateSupplier: vi.fn(),
    deleteSupplier: vi.fn(),
    listSupplierEntries: vi.fn(),
    createSupplierEntry: vi.fn(),
    reverseSupplierEntry: vi.fn(),
    returnSupplierProduct: vi.fn(),
    listProducts: vi.fn(),
  },
}));

function renderWithQuery(node: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

const sampleSupplier = {
  id: '11111111-1111-4111-8111-111111111111',
  company_id: 'company',
  branch_id: 'branch',
  branch_name: 'Central',
  name: 'Alpha Spares',
  phone: '9999999999',
  notes: '',
  opening_balance: '-2500.00',
  opening_balance_note: 'Old advance',
  is_active: true,
  total_purchased: '0.00',
  total_paid: '0.00',
  total_returned: '0.00',
  net_balance: '-2500.00',
  balance_due: '0.00',
  receivable_balance: '2500.00',
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

describe('Opening Balance UI', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(inventoryApi.listSuppliers).mockResolvedValue({
      results: [sampleSupplier],
      count: 1,
      summary: {
        total_suppliers: 1,
        active_suppliers: 1,
        total_purchased: '0.00',
        total_paid: '0.00',
        total_returned: '0.00',
        total_balance_due: '0.00',
        total_receivable_balance: '2500.00',
      },
    });
    vi.mocked(inventoryApi.createSupplier).mockResolvedValue({
      ...sampleSupplier,
      id: '22222222-2222-4222-8222-222222222222',
      name: 'Beta Paints',
      opening_balance: '5000.00',
      balance_due: '5000.00',
      receivable_balance: '0.00',
    });
    vi.mocked(inventoryApi.updateSupplier).mockResolvedValue({
      ...sampleSupplier,
      opening_balance: '-3200.00',
      receivable_balance: '3200.00',
    });
    vi.mocked(garageApi.people).mockResolvedValue({
      count: 0,
      previous: null,
      next: null,
      results: [],
    } as never);
    vi.mocked(garageApi.payments).mockResolvedValue({
      count: 0,
      previous: null,
      next: null,
      results: [],
    });
    vi.mocked(garageApi.createPerson).mockResolvedValue({
      id: 'person-new',
      branch_id: 'branch',
      branch_name: 'Central',
      name: 'Ravi',
      phone: '',
      opening_balance: '-1500.00',
      opening_balance_note: 'Advance',
      is_active: true,
      status_version: 0,
      created_at: '2026-12-01T00:00:00Z',
      updated_at: '2026-12-01T00:00:00Z',
    } as never);
    vi.mocked(accountingAccounts).mockResolvedValue([]);
  });

  it('adds a supplier with payable opening balance and edits a supplier with receivable opening balance', async () => {
    renderWithQuery(
      <SupplierCreditPanel
        companyId="company"
        companyName="Test Co"
        userId="user"
        canWrite={true}
        defaultBranchId="branch"
      />,
    );

    expect(await screen.findByText('Total Receivable')).toBeInTheDocument();
    expect(screen.getAllByText('₹2,500.00').length).toBeGreaterThan(0);

    // Add Shop with Payable opening balance
    fireEvent.click(screen.getByRole('button', { name: 'Add Shop / Supplier' }));
    fireEvent.change(screen.getByPlaceholderText('e.g. Excellent Auto Parts'), {
      target: { value: 'Beta Paints' },
    });
    fireEvent.change(screen.getByLabelText('Opening balance amount'), {
      target: { value: '5000' },
    });
    fireEvent.change(screen.getByLabelText('Opening balance note'), {
      target: { value: 'Prior bill' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save Shop' }));

    await waitFor(() =>
      expect(inventoryApi.createSupplier).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Beta Paints',
          opening_balance: '5000.00',
          opening_balance_note: 'Prior bill',
        }),
      ),
    );

    // Edit Shop with Receivable opening balance
    fireEvent.click(screen.getAllByRole('button', { name: 'Edit Alpha Spares' })[0]);
    expect(screen.getByLabelText('Edit opening balance amount')).toHaveValue(2500);
    fireEvent.change(screen.getByLabelText('Edit opening balance amount'), {
      target: { value: '3200' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));

    await waitFor(() =>
      expect(inventoryApi.updateSupplier).toHaveBeenCalledWith(
        'company',
        sampleSupplier.id,
        expect.objectContaining({
          name: 'Alpha Spares',
          opening_balance: '-3200.00',
          opening_balance_note: 'Old advance',
        }),
      ),
    );
  });

  it('adds a worker with optional receivable (advance) opening balance', async () => {
    renderWithQuery(<LabourWorkspace />);
    fireEvent.click(screen.getByRole('button', { name: 'Add person' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Ravi' } });
    await screen.findByRole('option', { name: 'Central' });
    fireEvent.change(screen.getByLabelText('Branch'), { target: { value: 'branch' } });
    fireEvent.click(screen.getByRole('button', { name: 'Receivable (Advance)' }));
    fireEvent.change(screen.getByLabelText('Opening balance amount'), {
      target: { value: '1500' },
    });
    fireEvent.change(screen.getByLabelText('Opening balance note'), {
      target: { value: 'Advance' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() =>
      expect(garageApi.createPerson).toHaveBeenCalledWith(
        'company',
        'user',
        expect.objectContaining({
          name: 'Ravi',
          opening_balance: '-1500.00',
          opening_balance_note: 'Advance',
        }),
      ),
    );
  });
});
