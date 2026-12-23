import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { SupplierSelectField } from '../SupplierSelectField';
import { SupplierCreditPanel } from '../SupplierCreditPanel';
import { inventoryApi } from '../../../api/inventoryApi';

const companyId = '11111111-1111-4111-8111-111111111111';
const userId = '22222222-2222-4222-8222-222222222222';
const supId = '33333333-3333-4333-8333-333333333333';
const newSupId = '44444444-4444-4444-8444-444444444444';

vi.mock('../../../api/inventoryApi', () => ({
  inventoryApi: {
    listProducts: vi.fn(),
    listSuppliers: vi.fn(),
    createSupplier: vi.fn(),
    updateSupplier: vi.fn(),
    deleteSupplier: vi.fn(),
    listSupplierEntries: vi.fn(),
    createSupplierEntry: vi.fn(),
    returnSupplierProduct: vi.fn(),
    reverseSupplierEntry: vi.fn(),
  },
}));

const mockedApi = vi.mocked(inventoryApi);

const existingShop = {
  id: supId,
  company_id: companyId,
  branch_id: null,
  branch_name: null,
  name: 'Excellent Auto',
  phone: '9876543210',
  notes: '',
  is_active: true,
  total_purchased: '1000.00',
  total_paid: '200.00',
  total_returned: '0.00',
  balance_due: '800.00',
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

function renderWithClient(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedApi.listSuppliers.mockResolvedValue({
    count: 1,
    results: [existingShop],
    summary: {
      total_suppliers: 1,
      active_suppliers: 1,
      total_purchased: '1000.00',
      total_paid: '200.00',
      total_returned: '0.00',
      total_balance_due: '800.00',
    },
  });
});

describe('SupplierSelectField', () => {
  it('lists shared suppliers and creates a new shop inline', async () => {
    const onChange = vi.fn();
    mockedApi.createSupplier.mockResolvedValueOnce({
      ...existingShop,
      id: newSupId,
      name: 'Favourite Spares',
      total_purchased: '0.00',
      total_paid: '0.00',
      balance_due: '0.00',
    });

    renderWithClient(
      <SupplierSelectField
        userId={userId}
        companyId={companyId}
        value=""
        onChange={onChange}
      />,
    );

    expect(await screen.findByText(/Excellent Auto/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Add Shop/i }));
    fireEvent.change(screen.getByPlaceholderText('Shop name *'), {
      target: { value: 'Favourite Spares' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save Shop' }));

    await waitFor(() =>
      expect(mockedApi.createSupplier).toHaveBeenCalledWith(
        expect.objectContaining({ company_id: companyId, name: 'Favourite Spares' }),
      ),
    );
    expect(onChange).toHaveBeenCalledWith(newSupId);
  });
});

describe('SupplierCreditPanel', () => {
  it('removes standalone Credit Bill button while keeping Pay, Return, Statement, and Delete', async () => {
    renderWithClient(
      <SupplierCreditPanel
        companyId={companyId}
        companyName="VIRMS"
        userId={userId}
        canWrite={true}
      />,
    );

    expect((await screen.findAllByText('Excellent Auto')).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /Credit Bill/i })).toBeNull();
    expect(screen.getAllByRole('button', { name: 'Pay' }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole('button', { name: 'Return' }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole('button', { name: 'Statement' }).length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Delete Excellent Auto' })).toBeTruthy();
  });
});
