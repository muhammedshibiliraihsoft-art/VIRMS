import { beforeEach, describe, expect, it, vi } from 'vitest';
import { inventoryApi } from '../inventoryApi';
import { requestApi } from '../client';

vi.mock('../client', () => ({ requestApi: vi.fn() }));
const request = vi.mocked(requestApi);

const companyId = '11111111-1111-4111-8111-111111111111';
const branchId = '22222222-2222-4222-8222-222222222222';
const productId = '33333333-3333-4333-8333-333333333333';
const userId = '44444444-4444-4444-8444-444444444444';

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
  stock_qty: '5.00',
  is_active: true,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

const sampleMovement = {
  id: '55555555-5555-4555-8555-555555555555',
  company_id: companyId,
  branch_id: branchId,
  product_id: productId,
  product_name: 'Power Steering Pump',
  product_unit: 'pcs',
  movement_type: 'PURCHASE_IN',
  quantity: '3.00',
  balance_after: '8.00',
  unit_purchase_price: '4000.00',
  unit_retail_price: '5500.00',
  reference: 'PO-101',
  note: '',
  vehicle_expense_id: null,
  garage_cost_id: null,
  created_by_id: userId,
  created_at: '2026-12-01T00:00:00Z',
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe('inventoryApi', () => {
  it('builds listProducts query params and parses paginated response', async () => {
    request.mockResolvedValueOnce({
      count: 1,
      next: null,
      previous: null,
      results: [sampleProduct],
    });
    const res = await inventoryApi.listProducts({
      companyId,
      branchId,
      search: 'Steering',
      isActive: true,
      lowStockLte: '5.00',
      page: 2,
    });
    expect(res.results[0].margin).toBe('1500.00');
    expect(request).toHaveBeenCalledWith(
      `inventory/products/?company_id=${companyId}&page=2&branch_id=${branchId}&search=Steering&is_active=true&low_stock_lte=5.00`,
      { signal: undefined },
    );
  });

  it('omits stock_qty when calling updateProduct PATCH', async () => {
    request.mockResolvedValueOnce(sampleProduct);
    await inventoryApi.updateProduct(companyId, productId, {
      name: 'Updated Pump',
      stock_qty: '99.00',
    } as Record<string, unknown>);
    expect(request).toHaveBeenCalledWith(
      `inventory/products/${productId}/?company_id=${companyId}`,
      {
        method: 'PATCH',
        body: { name: 'Updated Pump' },
        headers: { 'Idempotency-Key': expect.any(String) },
      },
    );
  });

  it('posts stock-in and parses product + movement', async () => {
    request.mockResolvedValueOnce({
      product: { ...sampleProduct, stock_qty: '8.00' },
      movement: sampleMovement,
    });
    const res = await inventoryApi.recordStockIn(productId, {
      company_id: companyId,
      quantity: '3.00',
      reference: 'PO-101',
    });
    expect(res.product.stock_qty).toBe('8.00');
    expect(res.movement.movement_type).toBe('PURCHASE_IN');
    expect(request).toHaveBeenCalledWith(
      `inventory/products/${productId}/stock-in/`,
      {
        method: 'POST',
        body: {
          company_id: companyId,
          quantity: '3.00',
          reference: 'PO-101',
        },
        headers: { 'Idempotency-Key': expect.any(String) },
      },
    );
  });

  it('rejects malformed product responses', async () => {
    request.mockResolvedValueOnce({
      count: 1,
      next: null,
      previous: null,
      results: [{ ...sampleProduct, stock_qty: 'not-a-number' }],
    });
    await expect(inventoryApi.listProducts({ companyId })).rejects.toThrow(
      'Invalid product stock_qty.',
    );
  });
});
