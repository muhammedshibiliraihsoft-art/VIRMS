import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { InventoryPage } from '../InventoryPage';
import { inventoryApi } from '../../../api/inventoryApi';

const companyId = '11111111-1111-4111-8111-111111111111';
const branchId = '22222222-2222-4222-8222-222222222222';
const productId = '33333333-3333-4333-8333-333333333333';
const userId = '44444444-4444-4444-8444-444444444444';

vi.mock('../../../auth/AuthContext', () => ({
  useAuth: () => ({
    user: { id: userId, login_id: 'acc-1', account_kind: 'company', must_change_password: false },
    currentCompany: {
      id: companyId,
      name: 'Test Co',
      slug: 'test-co',
      is_active: true,
      company_wide_roles: ['accountant'],
      roles: ['accountant'],
      branches: [{ id: branchId, name: 'Central', roles: ['accountant'] }],
      branches_truncated: false,
    },
  }),
}));

vi.mock('../../../auth/RolePresentationContext', () => ({
  useCanPresentBusinessWriteActions: () => true,
}));

vi.mock('../../../api/inventoryApi', () => ({
  inventoryApi: {
    listProducts: vi.fn(),
    createProduct: vi.fn(),
    updateProduct: vi.fn(),
    deleteProduct: vi.fn(),
    recordStockIn: vi.fn(),
    listMovements: vi.fn(),
    reverseMovement: vi.fn(),
    listSuppliers: vi.fn(),
    updateSupplier: vi.fn(),
    deleteSupplier: vi.fn(),
  },
}));

const mockedApi = vi.mocked(inventoryApi);

const sampleProduct = {
  id: productId,
  company_id: companyId,
  branch_id: branchId,
  name: 'Power Steering Pump',
  sku: 'PS-100',
  unit: 'pcs',
  purchase_price: '4000.00',
  retail_price: '5500.00',
  margin: '1500.00',
  default_fitting_charge: '750.00',
  stock_qty: '3.00',
  is_active: true,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <InventoryPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedApi.listProducts.mockResolvedValue({
    count: 1,
    next: null,
    previous: null,
    results: [sampleProduct],
  });
  mockedApi.listSuppliers.mockResolvedValue({
    count: 0,
    results: [],
    summary: {
      total_suppliers: 0,
      active_suppliers: 0,
      total_purchased: '0.00',
      total_paid: '0.00',
      total_returned: '0.00',
      total_balance_due: '0.00',
    },
  });
  mockedApi.listMovements.mockResolvedValue({
    count: 1,
    next: null,
    previous: null,
    results: [
      {
        id: '55555555-5555-4555-8555-555555555555',
        company_id: companyId,
        branch_id: branchId,
        product_id: productId,
        product_name: 'Power Steering Pump',
        product_unit: 'pcs',
        movement_type: 'OPENING',
        quantity: '3.00',
        balance_after: '3.00',
        unit_purchase_price: '4000.00',
        unit_retail_price: '5500.00',
        reference: 'OPEN-1',
        note: '',
        vehicle_expense_id: null,
        garage_cost_id: null,
        created_by_id: userId,
        created_at: '2026-12-01T00:00:00Z',
      },
    ],
  });
});

describe('InventoryPage', () => {
  it('renders KPI cards and product table, and supports Add/Edit/Stock-In/History modals', async () => {
    renderPage();

    expect((await screen.findAllByText('Power Steering Pump')).length).toBeGreaterThan(0);
    expect(screen.getByText('Total Products')).toBeTruthy();

    // 1. Add Product Modal (Unit select defaults to 'pcs', blank SKU allowed)
    fireEvent.click(screen.getByRole('button', { name: /Add Product/i }));
    const addDialog = await screen.findByRole('dialog', { name: 'Add Inventory Product' });
    const unitSelect = within(addDialog).getByLabelText('Unit') as HTMLSelectElement;
    expect(unitSelect.tagName).toBe('SELECT');
    expect(unitSelect.value).toBe('pcs');
    expect(within(addDialog).getByPlaceholderText('Auto-generated if left blank')).toBeTruthy();
    mockedApi.createProduct.mockResolvedValueOnce(sampleProduct);
    fireEvent.change(within(addDialog).getByPlaceholderText(/Power Steering Pump/i), {
      target: { value: 'Brake Pad' },
    });
    const numberInputs = addDialog.querySelectorAll('input[type="number"]');
    fireEvent.change(numberInputs[0], { target: { value: '500.00' } });
    fireEvent.change(numberInputs[1], { target: { value: '800.00' } });
    fireEvent.click(within(addDialog).getByRole('button', { name: 'Create Product' }));
    const confirmWithoutSupplierBtn = await within(addDialog).findByRole('button', {
      name: /OK, Create Without Supplier/i,
    });
    fireEvent.click(confirmWithoutSupplierBtn);
    await waitFor(() =>
      expect(mockedApi.createProduct).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Brake Pad',
          sku: '',
          unit: 'pcs',
        }),
      ),
    );

    // 2. Edit Product Modal (no stock_qty input, purchase price locked while stock > 0)
    fireEvent.click(screen.getByRole('button', { name: 'Edit Power Steering Pump' }));
    const editDialog = await screen.findByRole('dialog', {
      name: 'Edit Power Steering Pump',
    });
    expect(within(editDialog).queryByLabelText(/stock_qty/i)).toBeNull();
    const editPurchaseInput = within(editDialog).getByLabelText(/Purchase Price/i) as HTMLInputElement;
    expect(editPurchaseInput.disabled).toBe(true);
    mockedApi.updateProduct.mockResolvedValueOnce(sampleProduct);
    fireEvent.click(within(editDialog).getByRole('button', { name: 'Save Changes' }));
    await waitFor(() => expect(mockedApi.updateProduct).toHaveBeenCalledTimes(1));

    // 3. Stock-In Modal
    const stockButtons = screen.getAllByRole('button', { name: '+ Stock' });
    fireEvent.click(stockButtons[0]);
    const stockDialog = await screen.findByRole('dialog', {
      name: '+ Add Stock — Power Steering Pump',
    });
    mockedApi.recordStockIn.mockResolvedValueOnce({
      product: { ...sampleProduct, stock_qty: '5.00' },
      movement: {
        id: '66666666-6666-4666-8666-666666666666',
        company_id: companyId,
        branch_id: branchId,
        product_id: productId,
        product_name: 'Power Steering Pump',
        product_unit: 'pcs',
        movement_type: 'PURCHASE_IN',
        quantity: '2.00',
        balance_after: '5.00',
        unit_purchase_price: '4000.00',
        unit_retail_price: '5500.00',
        reference: 'PO-2',
        note: '',
        vehicle_expense_id: null,
        garage_cost_id: null,
        created_by_id: userId,
        created_at: '2026-12-01T00:00:00Z',
      },
    });
    fireEvent.change(stockDialog.querySelector('input[type="number"]')!, {
      target: { value: '2.00' },
    });
    fireEvent.click(within(stockDialog).getByRole('button', { name: 'Confirm Stock-In' }));
    await waitFor(() => expect(mockedApi.recordStockIn).toHaveBeenCalledTimes(1));

    // 4. History Modal
    fireEvent.click(screen.getByRole('button', { name: 'History for Power Steering Pump' }));
    const histDialog = await screen.findByRole('dialog', {
      name: 'Stock History — Power Steering Pump',
    });
    expect(await within(histDialog).findByText('OPENING')).toBeTruthy();
  });
});
