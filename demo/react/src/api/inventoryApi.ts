import { requestApi } from './client';
import { acquireIdempotencyIntent, releaseIdempotencyIntent } from './idempotency';
import type { ApiPage } from './phase5Api';

export type InventoryMovementType =
  | 'OPENING'
  | 'PURCHASE_IN'
  | 'VEHICLE_OUT'
  | 'GARAGE_OUT'
  | 'RETURN_IN'
  | 'ADJUSTMENT';

export type InventoryPriceType = 'PURCHASE' | 'RETAIL';

export interface InventoryProduct {
  id: string;
  company_id: string;
  branch_id: string;
  name: string;
  sku: string;
  category_id?: string | null;
  category_name?: string | null;
  default_supplier_id?: string | null;
  default_supplier_name?: string | null;
  unit: string;
  purchase_price: string;
  retail_price: string;
  margin: string;
  default_fitting_charge: string;
  stock_qty: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface StockMovement {
  id: string;
  company_id: string;
  branch_id: string;
  product_id: string;
  product_name: string;
  product_unit: string;
  movement_type: InventoryMovementType;
  quantity: string;
  balance_after: string;
  unit_purchase_price: string;
  unit_retail_price: string;
  reference: string;
  note: string;
  vehicle_expense_id: string | null;
  garage_cost_id: string | null;
  can_reverse?: boolean;
  created_by_id: string;
  created_at: string;
}

export interface DeleteEntityResponse<T> {
  deleted: boolean;
  mode: 'deleted' | 'deactivated';
  message: string;
  product_id?: string;
  supplier_id?: string;
  product?: T;
  supplier?: T;
}

export interface ReverseStockMovementResponse {
  product: InventoryProduct;
  adjustment_movement: StockMovement;
  reversed_movement_id: string;
  linked_supplier_entry_reversed: boolean;
}

export interface InventoryProductSummary {
  total_products: number;
  low_stock_count: number;
  out_of_stock_count: number;
  total_stock_value: string;
}

export interface InventoryProductPage extends ApiPage<InventoryProduct> {
  summary?: InventoryProductSummary;
}

export interface InventoryProductListFilters {
  companyId: string;
  branchId?: string;
  search?: string;
  isActive?: boolean;
  lowStockLte?: string;
  page?: number;
}

export interface CreateInventoryProductInput {
  company_id: string;
  branch_id: string;
  name: string;
  sku?: string;
  category_id?: string | null;
  default_supplier_id?: string | null;
  unit?: string;
  purchase_price: string;
  retail_price: string;
  default_fitting_charge?: string;
  opening_stock?: string;
  add_opening_to_supplier_credit?: boolean;
  reference?: string;
  note?: string;
}

export interface UpdateInventoryProductInput {
  name?: string;
  sku?: string;
  category_id?: string | null;
  default_supplier_id?: string | null;
  unit?: string;
  purchase_price?: string;
  retail_price?: string;
  default_fitting_charge?: string;
  is_active?: boolean;
}

export interface RecordStockInInput {
  company_id: string;
  quantity: string;
  purchase_price?: string;
  retail_price?: string;
  reference?: string;
  note?: string;
  supplier_id?: string | null;
}

export type SupplierEntryType = 'PURCHASE' | 'PAYMENT' | 'RETURN';
export type SupplierPaymentMode = '' | 'CASH' | 'BANK' | 'UPI';

export interface InventorySupplier {
  id: string;
  company_id: string;
  branch_id: string | null;
  branch_name: string | null;
  name: string;
  phone: string;
  notes: string;
  opening_balance?: string;
  opening_balance_note?: string;
  is_active: boolean;
  total_purchased: string;
  total_paid: string;
  total_returned: string;
  net_balance?: string;
  balance_due: string;
  receivable_balance?: string;
  created_at: string;
  updated_at: string;
}

export interface SupplierSummary {
  total_suppliers: number;
  active_suppliers: number;
  total_purchased: string;
  total_paid: string;
  total_returned: string;
  total_balance_due: string;
  total_receivable_balance?: string;
}

export interface SupplierListResponse {
  results: InventorySupplier[];
  count: number;
  summary: SupplierSummary;
}

export interface SupplierLedgerEntry {
  id: string;
  supplier_id: string;
  company_id: string;
  branch_id: string | null;
  entry_type: SupplierEntryType;
  amount: string;
  discount_amount?: string;
  discount_reason?: string;
  gross_amount?: string;
  payment_mode: SupplierPaymentMode;
  reference: string;
  description: string;
  effective_at: string;
  stock_movement_id: string | null;
  vehicle_expense_id?: string | null;
  garage_cost_id?: string | null;
  is_reversed: boolean;
  reversal_reason: string | null;
  reversed_at: string | null;
  running_balance: string | null;
  created_by_id: string;
  created_at: string;
}

export interface SupplierEntriesResponse {
  supplier: InventorySupplier;
  results: SupplierLedgerEntry[];
  count: number;
}

export interface CreateSupplierInput {
  company_id: string;
  branch_id?: string | null;
  name: string;
  phone?: string;
  notes?: string;
  opening_balance?: string;
  opening_balance_note?: string;
}

export interface UpdateSupplierInput {
  name?: string;
  phone?: string;
  notes?: string;
  opening_balance?: string;
  opening_balance_note?: string;
  is_active?: boolean;
}

export interface CreateSupplierEntryInput {
  company_id: string;
  branch_id?: string | null;
  entry_type: SupplierEntryType;
  amount: string;
  discount_amount?: string;
  discount_reason?: string;
  paid_now_amount?: string;
  payment_mode?: SupplierPaymentMode;
  reference?: string;
  description?: string;
  effective_at?: string;
}

export interface SupplierProductReturnInput {
  company_id: string;
  product_id: string;
  quantity: string;
  unit_price?: string;
  reference?: string;
  description?: string;
  effective_at?: string;
}

export interface StockMovementListFilters {
  companyId: string;
  branchId?: string;
  productId?: string;
  movementType?: InventoryMovementType;
  page?: number;
}

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const decimalPattern = /^-?\d+\.\d{2}$/;
const movementTypes: readonly InventoryMovementType[] = [
  'OPENING',
  'PURCHASE_IN',
  'VEHICLE_OUT',
  'GARAGE_OUT',
  'RETURN_IN',
  'ADJUSTMENT',
];

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value);

function requireUuid(value: unknown, label: string): asserts value is string {
  if (typeof value !== 'string' || !uuid.test(value)) {
    throw new Error(`Invalid ${label}.`);
  }
}

function requireDecimal(value: unknown, label: string): asserts value is string {
  if (typeof value !== 'string' || !decimalPattern.test(value)) {
    throw new Error(`Invalid ${label}.`);
  }
}

function parseProduct(value: unknown): InventoryProduct {
  if (!isRecord(value)) throw new Error('Invalid Inventory product response.');
  requireUuid(value.id, 'product id');
  requireUuid(value.company_id, 'company_id');
  requireUuid(value.branch_id, 'branch_id');
  for (const field of ['name', 'sku', 'unit', 'created_at', 'updated_at']) {
    if (typeof value[field] !== 'string') {
      throw new Error(`Invalid Inventory product ${field}.`);
    }
  }
  for (const field of [
    'purchase_price',
    'retail_price',
    'margin',
    'default_fitting_charge',
    'stock_qty',
  ]) {
    requireDecimal(value[field], `product ${field}`);
  }
  if (typeof value.is_active !== 'boolean') {
    throw new Error('Invalid Inventory product is_active.');
  }
  return value as unknown as InventoryProduct;
}

function parseMovement(value: unknown): StockMovement {
  if (!isRecord(value)) throw new Error('Invalid Stock movement response.');
  requireUuid(value.id, 'movement id');
  requireUuid(value.company_id, 'company_id');
  requireUuid(value.branch_id, 'branch_id');
  requireUuid(value.product_id, 'product_id');
  requireUuid(value.created_by_id, 'created_by_id');
  if (
    value.vehicle_expense_id !== null &&
    value.vehicle_expense_id !== undefined
  ) {
    requireUuid(value.vehicle_expense_id, 'vehicle_expense_id');
  }
  if (value.garage_cost_id !== null && value.garage_cost_id !== undefined) {
    requireUuid(value.garage_cost_id, 'garage_cost_id');
  }
  if (
    typeof value.movement_type !== 'string' ||
    !movementTypes.includes(value.movement_type as InventoryMovementType)
  ) {
    throw new Error('Invalid Stock movement type.');
  }
  for (const field of ['product_name', 'product_unit', 'reference', 'note', 'created_at']) {
    if (typeof value[field] !== 'string') {
      throw new Error(`Invalid Stock movement ${field}.`);
    }
  }
  for (const field of [
    'quantity',
    'balance_after',
    'unit_purchase_price',
    'unit_retail_price',
  ]) {
    requireDecimal(value[field], `movement ${field}`);
  }
  return value as unknown as StockMovement;
}

function parsePage<T>(value: unknown, parseRow: (row: unknown) => T): ApiPage<T> {
  if (
    !isRecord(value) ||
    !Number.isSafeInteger(value.count) ||
    Number(value.count) < 0 ||
    !Array.isArray(value.results) ||
    !(value.next === null || typeof value.next === 'string') ||
    !(value.previous === null || typeof value.previous === 'string')
  ) {
    throw new Error('Invalid Inventory page response.');
  }
  return {
    count: value.count as number,
    next: value.next as string | null,
    previous: value.previous as string | null,
    results: value.results.map(parseRow),
  };
}

async function inventoryMutation<T>(
  companyId: string,
  method: 'POST' | 'PATCH' | 'DELETE',
  path: string,
  body: unknown,
): Promise<T> {
  const { key, storageKey } = await acquireIdempotencyIntent(
    'inventory',
    [companyId],
    method,
    path,
    body,
    'Inventory changes cannot be saved because browser retry storage is unavailable.',
  );
  const result = await requestApi<T>(path, {
    method,
    body,
    headers: { 'Idempotency-Key': key },
  });
  releaseIdempotencyIntent(storageKey, key);
  return result;
}

export const inventoryApi = {
  async listProducts(
    filters: InventoryProductListFilters,
    signal?: AbortSignal,
  ): Promise<InventoryProductPage> {
    requireUuid(filters.companyId, 'companyId');
    const query = new URLSearchParams({
      company_id: filters.companyId,
      page: String(filters.page ?? 1),
    });
    if (filters.branchId) {
      requireUuid(filters.branchId, 'branchId');
      query.set('branch_id', filters.branchId);
    }
    if (filters.search?.trim()) query.set('search', filters.search.trim());
    if (filters.isActive !== undefined) {
      query.set('is_active', filters.isActive ? 'true' : 'false');
    }
    if (filters.lowStockLte !== undefined && filters.lowStockLte !== '') {
      query.set('low_stock_lte', filters.lowStockLte);
    }
    const payload = await requestApi<unknown>(`inventory/products/?${query}`, { signal });
    const parsed = parsePage(payload, parseProduct) as InventoryProductPage;
    if (isRecord(payload) && isRecord(payload.summary)) {
      parsed.summary = {
        total_products: Number(payload.summary.total_products ?? parsed.count),
        low_stock_count: Number(payload.summary.low_stock_count ?? 0),
        out_of_stock_count: Number(payload.summary.out_of_stock_count ?? 0),
        total_stock_value: String(payload.summary.total_stock_value ?? '0.00'),
      };
    }
    return parsed;
  },

  async retrieveProduct(
    companyId: string,
    productId: string,
    signal?: AbortSignal,
  ): Promise<InventoryProduct> {
    requireUuid(companyId, 'companyId');
    requireUuid(productId, 'productId');
    const payload = await requestApi<unknown>(
      `inventory/products/${encodeURIComponent(productId)}/?company_id=${encodeURIComponent(companyId)}`,
      { signal },
    );
    return parseProduct(payload);
  },

  async createProduct(input: CreateInventoryProductInput): Promise<InventoryProduct> {
    requireUuid(input.company_id, 'company_id');
    requireUuid(input.branch_id, 'branch_id');
    const payload = await inventoryMutation<unknown>(
      input.company_id,
      'POST',
      'inventory/products/',
      input,
    );
    return parseProduct(payload);
  },

  async updateProduct(
    companyId: string,
    productId: string,
    input: UpdateInventoryProductInput,
  ): Promise<InventoryProduct> {
    requireUuid(companyId, 'companyId');
    requireUuid(productId, 'productId');
    // Never send stock_qty on PATCH; stock changes only via stock-in or expense consumption.
    const { ...safeBody } = input as UpdateInventoryProductInput & { stock_qty?: unknown };
    delete safeBody.stock_qty;
    const payload = await inventoryMutation<unknown>(
      companyId,
      'PATCH',
      `inventory/products/${encodeURIComponent(productId)}/?company_id=${encodeURIComponent(companyId)}`,
      safeBody,
    );
    return parseProduct(payload);
  },

  async deleteProduct(
    companyId: string,
    productId: string,
  ): Promise<DeleteEntityResponse<InventoryProduct>> {
    requireUuid(companyId, 'companyId');
    requireUuid(productId, 'productId');
    return inventoryMutation<DeleteEntityResponse<InventoryProduct>>(
      companyId,
      'DELETE',
      `inventory/products/${encodeURIComponent(productId)}/?company_id=${encodeURIComponent(companyId)}`,
      { company_id: companyId },
    );
  },

  async reverseMovement(
    companyId: string,
    movementId: string,
    reason: string,
  ): Promise<ReverseStockMovementResponse> {
    requireUuid(companyId, 'companyId');
    requireUuid(movementId, 'movementId');
    return inventoryMutation<ReverseStockMovementResponse>(
      companyId,
      'POST',
      `inventory/movements/${encodeURIComponent(movementId)}/reverse/`,
      { company_id: companyId, reason },
    );
  },

  async recordStockIn(
    productId: string,
    input: RecordStockInInput,
  ): Promise<{ product: InventoryProduct; movement: StockMovement }> {
    requireUuid(productId, 'productId');
    requireUuid(input.company_id, 'company_id');
    const payload = await inventoryMutation<unknown>(
      input.company_id,
      'POST',
      `inventory/products/${encodeURIComponent(productId)}/stock-in/`,
      input,
    );
    if (!isRecord(payload)) {
      throw new Error('Invalid Stock-in response.');
    }
    return {
      product: parseProduct(payload.product),
      movement: parseMovement(payload.movement),
    };
  },

  async listMovements(
    filters: StockMovementListFilters,
    signal?: AbortSignal,
  ): Promise<ApiPage<StockMovement>> {
    requireUuid(filters.companyId, 'companyId');
    const query = new URLSearchParams({
      company_id: filters.companyId,
      page: String(filters.page ?? 1),
    });
    if (filters.branchId) {
      requireUuid(filters.branchId, 'branchId');
      query.set('branch_id', filters.branchId);
    }
    if (filters.productId) {
      requireUuid(filters.productId, 'productId');
      query.set('product_id', filters.productId);
    }
    if (filters.movementType) {
      query.set('movement_type', filters.movementType);
    }
    const payload = await requestApi<unknown>(`inventory/movements/?${query}`, { signal });
    return parsePage(payload, parseMovement);
  },

  async listSuppliers(
    companyId: string,
    opts?: { search?: string; isActive?: boolean },
    signal?: AbortSignal,
  ): Promise<SupplierListResponse> {
    requireUuid(companyId, 'companyId');
    const query = new URLSearchParams({ company_id: companyId });
    if (opts?.search?.trim()) query.set('search', opts.search.trim());
    if (opts?.isActive !== undefined) query.set('is_active', String(opts.isActive));
    return requestApi<SupplierListResponse>(`inventory/suppliers/?${query}`, { signal });
  },

  async createSupplier(input: CreateSupplierInput): Promise<InventorySupplier> {
    requireUuid(input.company_id, 'company_id');
    return inventoryMutation<InventorySupplier>(
      input.company_id,
      'POST',
      'inventory/suppliers/',
      input,
    );
  },

  async updateSupplier(
    companyId: string,
    supplierId: string,
    input: UpdateSupplierInput,
  ): Promise<InventorySupplier> {
    requireUuid(companyId, 'companyId');
    requireUuid(supplierId, 'supplierId');
    return inventoryMutation<InventorySupplier>(
      companyId,
      'PATCH',
      `inventory/suppliers/${encodeURIComponent(supplierId)}/?company_id=${encodeURIComponent(companyId)}`,
      { company_id: companyId, ...input },
    );
  },

  async deleteSupplier(
    companyId: string,
    supplierId: string,
  ): Promise<DeleteEntityResponse<InventorySupplier>> {
    requireUuid(companyId, 'companyId');
    requireUuid(supplierId, 'supplierId');
    return inventoryMutation<DeleteEntityResponse<InventorySupplier>>(
      companyId,
      'DELETE',
      `inventory/suppliers/${encodeURIComponent(supplierId)}/?company_id=${encodeURIComponent(companyId)}`,
      { company_id: companyId },
    );
  },

  async listSupplierEntries(
    companyId: string,
    supplierId: string,
    signal?: AbortSignal,
  ): Promise<SupplierEntriesResponse> {
    requireUuid(companyId, 'companyId');
    requireUuid(supplierId, 'supplierId');
    const query = new URLSearchParams({ company_id: companyId });
    return requestApi<SupplierEntriesResponse>(
      `inventory/suppliers/${encodeURIComponent(supplierId)}/entries/?${query}`,
      { signal },
    );
  },

  async createSupplierEntry(
    supplierId: string,
    input: CreateSupplierEntryInput,
  ): Promise<{
    supplier: InventorySupplier;
    entry: SupplierLedgerEntry;
    paired_payment: SupplierLedgerEntry | null;
  }> {
    requireUuid(input.company_id, 'company_id');
    requireUuid(supplierId, 'supplierId');
    return inventoryMutation(
      input.company_id,
      'POST',
      `inventory/suppliers/${encodeURIComponent(supplierId)}/entries/`,
      input,
    );
  },

  async reverseSupplierEntry(
    companyId: string,
    supplierId: string,
    entryId: string,
    reason: string,
  ): Promise<{
    supplier: InventorySupplier;
    entry: SupplierLedgerEntry;
    reversal_id: string;
  }> {
    requireUuid(companyId, 'companyId');
    requireUuid(supplierId, 'supplierId');
    requireUuid(entryId, 'entryId');
    return inventoryMutation(
      companyId,
      'POST',
      `inventory/suppliers/${encodeURIComponent(supplierId)}/entries/${encodeURIComponent(entryId)}/reverse/`,
      { company_id: companyId, reason },
    );
  },

  async returnSupplierProduct(
    supplierId: string,
    input: SupplierProductReturnInput,
  ): Promise<{
    supplier: InventorySupplier;
    entry: SupplierLedgerEntry;
    product: InventoryProduct;
    movement: StockMovement;
  }> {
    requireUuid(input.company_id, 'company_id');
    requireUuid(supplierId, 'supplierId');
    requireUuid(input.product_id, 'product_id');
    return inventoryMutation(
      input.company_id,
      'POST',
      `inventory/suppliers/${encodeURIComponent(supplierId)}/product-return/`,
      input,
    );
  },
};
