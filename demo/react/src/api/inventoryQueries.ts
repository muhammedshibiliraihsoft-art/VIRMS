import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CreateInventoryProductInput,
  inventoryApi,
  InventoryProductListFilters,
  RecordStockInInput,
  StockMovementListFilters,
  UpdateInventoryProductInput,
} from './inventoryApi';
import { queryKeys } from './queryKeys';

export function useInventoryProducts(
  userId: string,
  filters: InventoryProductListFilters,
  options?: { enabled?: boolean },
) {
  return useQuery({
    queryKey: queryKeys.inventory.products(userId, filters.companyId, filters),
    queryFn: ({ signal }) => inventoryApi.listProducts(filters, signal),
    enabled: Boolean(userId && filters.companyId) && (options?.enabled ?? true),
    retry: false,
  });
}

export function useInventoryMovements(
  userId: string,
  filters: StockMovementListFilters,
  options?: { enabled?: boolean },
) {
  return useQuery({
    queryKey: queryKeys.inventory.movements(userId, filters.companyId, filters),
    queryFn: ({ signal }) => inventoryApi.listMovements(filters, signal),
    enabled: Boolean(userId && filters.companyId) && (options?.enabled ?? true),
    retry: false,
  });
}

async function invalidateInventoryAndPool(
  queryClient: ReturnType<typeof useQueryClient>,
  userId: string,
  companyId: string,
) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: queryKeys.inventory.base(userId, companyId) }),
    queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId, 'owner-portal', 'company-pool-summary'] }),
    queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId, 'garage', 'company-pool-summary'] }),
  ]);
}

export function useCreateInventoryProduct(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: CreateInventoryProductInput) => inventoryApi.createProduct(input),
    onSuccess: async () => {
      await invalidateInventoryAndPool(queryClient, userId, companyId);
    },
  });
}

export function useUpdateInventoryProduct(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      productId,
      input,
    }: {
      productId: string;
      input: UpdateInventoryProductInput;
    }) => inventoryApi.updateProduct(companyId, productId, input),
    onSuccess: async () => {
      await invalidateInventoryAndPool(queryClient, userId, companyId);
    },
  });
}

export function useRecordStockIn(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      productId,
      input,
    }: {
      productId: string;
      input: RecordStockInInput;
    }) => inventoryApi.recordStockIn(productId, input),
    onSuccess: async () => {
      await invalidateInventoryAndPool(queryClient, userId, companyId);
    },
  });
}
