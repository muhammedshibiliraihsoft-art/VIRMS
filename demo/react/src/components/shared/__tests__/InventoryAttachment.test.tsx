import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  computeInventoryTotal,
} from '../InventoryAttachmentSection';
import { GarageCustomerFinance } from '../GarageCustomerFinance';
import { garageApi, GarageJob } from '../../../api/garageApi';
import { inventoryApi } from '../../../api/inventoryApi';

const companyId = '11111111-1111-4111-8111-111111111111';
const branchId = '22222222-2222-4222-8222-222222222222';
const jobId = '33333333-3333-4333-8333-333333333333';
const userId = '44444444-4444-4444-8444-444444444444';
const productId = '55555555-5555-4555-8555-555555555555';

vi.mock('../../../api/garageApi', () => ({
  garageApi: {
    customerCosts: vi.fn(),
    charges: vi.fn(),
    customerCost: vi.fn(),
  },
}));

vi.mock('../../../api/accountingApi', () => ({
  accountingAccounts: vi.fn().mockResolvedValue([]),
}));

vi.mock('../../../api/inventoryApi', () => ({
  inventoryApi: {
    listProducts: vi.fn(),
    createProduct: vi.fn(),
    recordStockIn: vi.fn(),
  },
}));

const mockedGarageApi = vi.mocked(garageApi);
const mockedInventoryApi = vi.mocked(inventoryApi);

const job: GarageJob = {
  id: jobId,
  vehicle_id: '66666666-6666-4666-8666-666666666666',
  branch_id: branchId,
  vehicle_registration: 'KL01AB1234',
  vehicle_model: 'Sedan',
  branch_name: 'Central',
  context: 'EXTERNAL_CUSTOMER',
  contact_name: 'Customer',
  contact_phone: '',
  status: 'OPEN',
  status_version: 0,
  created_at: '2026-12-01T00:00:00Z',
  customer_charge: '5000.00',
  charge_version: 1,
  received: '0.00',
  outstanding: '5000.00',
  customer_cost_total: '0.00',
};

const product = {
  id: productId,
  company_id: companyId,
  branch_id: branchId,
  name: 'Power Steering Pump',
  sku: 'PS-100',
  unit: 'pcs',
  purchase_price: '1000.00',
  retail_price: '1500.00',
  margin: '500.00',
  default_fitting_charge: '250.00',
  stock_qty: '3.00',
  is_active: true,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

function renderFinance() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <GarageCustomerFinance
        companyId={companyId}
        userId={userId}
        job={job}
        accountingEnabled={true}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedGarageApi.customerCosts.mockResolvedValue({
    count: 0,
    next: null,
    previous: null,
    results: [],
  });
  mockedInventoryApi.listProducts.mockResolvedValue({
    count: 1,
    next: null,
    previous: null,
    results: [product],
  });
});

describe('GarageCustomerFinance inventory auto-price integration', () => {
  it('prefills default_fitting_charge, switches Purchase/Retail, blocks qty > stock, and submits inventory payload', async () => {
    renderFinance();

    fireEvent.click(await screen.findByRole('button', { name: 'Add cost' }));
    const combobox = await screen.findByRole('combobox', { name: 'Inventory product' });
    fireEvent.focus(combobox);
    const option = await screen.findByRole('option', { name: /Power Steering Pump/i });

    // Select product -> prefills fitting_charge=250.00, qty=1, PURCHASE=1000.00 => 1250.00
    fireEvent.click(option);
    expect(screen.getByText('₹1250.00')).toBeTruthy();

    // Switch to RETAIL => 1500 + 250 = 1750.00
    fireEvent.click(screen.getByRole('button', { name: /Retail Price/i }));
    expect(screen.getByText('₹1750.00')).toBeTruthy();

    // Set fitting_charge to 0 => 1500.00
    const fittingInput = document.getElementById('garage-cost-inv-fitting') as HTMLInputElement;
    fireEvent.change(fittingInput, { target: { value: '0.00' } });
    expect(screen.getAllByText('₹1500.00').length).toBeGreaterThan(0);

    // Quantity > stock blocks submit
    const qtyInput = document.getElementById('garage-cost-inv-qty') as HTMLInputElement;
    fireEvent.change(qtyInput, { target: { value: '10' } });
    expect(await screen.findByText(/Insufficient stock/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Save' }).hasAttribute('disabled')).toBe(true);

    // Valid quantity 2 => 2 * 1500 = 3000.00
    fireEvent.change(qtyInput, { target: { value: '2' } });
    expect(screen.getByText('₹3000.00')).toBeTruthy();

    fireEvent.change(screen.getByLabelText('Description (optional)'), {
      target: { value: 'Steering pump' },
    });
    fireEvent.change(screen.getByLabelText('Voucher / bill number'), {
      target: { value: 'GC-101' },
    });
    mockedGarageApi.customerCost.mockResolvedValueOnce({
      id: '77777777-7777-4777-8777-777777777777',
      version: 0,
      description: 'Steering pump',
      amount: '3000.00',
      paid: '0.00',
      refunded: '0.00',
      payable: '3000.00',
      reference: 'GC-101',
      actor_id: userId,
      created_at: '2026-12-01T00:00:00Z',
    });

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(mockedGarageApi.customerCost).toHaveBeenCalledWith(companyId, userId, jobId, {
        description: 'Steering pump',
        reference: 'GC-101',
        inventory_product_id: productId,
        inventory_quantity: '2',
        inventory_price_type: 'RETAIL',
        fitting_charge: '0.00',
      }),
    );
  });

  it('preserves manual entry without inventory product', async () => {
    renderFinance();
    fireEvent.click(await screen.findByRole('button', { name: 'Add cost' }));
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '450.00' } });
    fireEvent.change(screen.getByLabelText('Description (optional)'), { target: { value: 'Towing' } });
    fireEvent.change(screen.getByLabelText('Voucher / bill number'), {
      target: { value: 'GC-MANUAL-1' },
    });
    mockedGarageApi.customerCost.mockResolvedValueOnce({
      id: '88888888-8888-4888-8888-888888888888',
      version: 0,
      description: 'Towing',
      amount: '450.00',
      paid: '0.00',
      refunded: '0.00',
      payable: '450.00',
      reference: 'GC-MANUAL-1',
      actor_id: userId,
      created_at: '2026-12-01T00:00:00Z',
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(mockedGarageApi.customerCost).toHaveBeenCalledWith(companyId, userId, jobId, {
        amount: '450.00',
        description: 'Towing',
        reference: 'GC-MANUAL-1',
      }),
    );
  });

  it('uses exact half-up decimal rounding matching backend lock_and_quote_stock', () => {
    const calc = computeInventoryTotal(
      { ...product, purchase_price: '3.35', stock_qty: '10.00' },
      '0.30',
      'PURCHASE',
      '0.00',
    );
    expect(calc.stockError).toBeNull();
    expect(calc.totalStr).toBe('1.01');
  });

  it('allows creating a new branch product and recording quick stock-in inline without losing form state', async () => {
    mockedInventoryApi.listProducts.mockResolvedValue({
      count: 0,
      next: null,
      previous: null,
      results: [],
    });
    const createdProduct = { ...product, stock_qty: '1.00', retail_price: '200.00', purchase_price: '120.00' };
    mockedInventoryApi.createProduct.mockResolvedValueOnce(createdProduct);
    mockedInventoryApi.recordStockIn.mockResolvedValueOnce({} as never);

    renderFinance();
    fireEvent.click(await screen.findByRole('button', { name: 'Add cost' }));
    fireEvent.click(screen.getByRole('button', { name: 'Toggle product list' }));
    fireEvent.click(await screen.findByRole('button', { name: /Add new product to branch/i }));

    fireEvent.change(screen.getByLabelText('New product name'), { target: { value: 'Brake Pad' } });
    fireEvent.change(screen.getByLabelText('Purchase price'), { target: { value: '120.00' } });
    fireEvent.change(screen.getByLabelText('Retail price'), { target: { value: '200.00' } });
    fireEvent.change(screen.getByLabelText('Opening stock'), { target: { value: '1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create & Select' }));

    await waitFor(() => expect(mockedInventoryApi.createProduct).toHaveBeenCalledWith(
      expect.objectContaining({ company_id: companyId, branch_id: branchId, name: 'Brake Pad' }),
    ));

    const qtyInput = await screen.findByLabelText(/Quantity/i);
    fireEvent.change(qtyInput, { target: { value: '3' } });
    fireEvent.click(await screen.findByRole('button', { name: /Quick Stock-In/i }));
    fireEvent.change(screen.getByLabelText('Stock-in quantity'), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Record Stock-In' }));

    await waitFor(() => expect(mockedInventoryApi.recordStockIn).toHaveBeenCalledWith(
      createdProduct.id,
      { company_id: companyId, quantity: '5' },
    ));
  });
});
