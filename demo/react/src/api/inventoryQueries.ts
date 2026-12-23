import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CreateInventoryProductInput,
  CreateSupplierEntryInput,
  CreateSupplierInput,
  inventoryApi,
  InventoryProductListFilters,
  RecordStockInInput,
  StockMovementListFilters,
  SupplierProductReturnInput,
  UpdateInventoryProductInput,
  UpdateSupplierInput,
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
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
    },
  });
}

export function useDeleteInventoryProduct(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (productId: string) => inventoryApi.deleteProduct(companyId, productId),
    onSuccess: async () => {
      await invalidateInventoryAndPool(queryClient, userId, companyId);
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
    },
  });
}

export function useReverseStockMovement(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ movementId, reason }: { movementId: string; reason: string }) =>
      inventoryApi.reverseMovement(companyId, movementId, reason),
    onSuccess: async () => {
      await invalidateInventoryAndPool(queryClient, userId, companyId);
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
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
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
    },
  });
}

export function useSuppliers(
  userId: string,
  companyId: string,
  opts?: { search?: string; isActive?: boolean; enabled?: boolean },
) {
  return useQuery({
    queryKey: ['inventory-suppliers', userId, companyId, opts?.search ?? '', opts?.isActive ?? 'all'] as const,
    queryFn: ({ signal }) =>
      inventoryApi.listSuppliers(
        companyId,
        { search: opts?.search, isActive: opts?.isActive },
        signal,
      ),
    enabled: Boolean(userId && companyId) && (opts?.enabled ?? true),
    retry: false,
  });
}

export function useSupplierEntries(
  userId: string,
  companyId: string,
  supplierId: string | null | undefined,
) {
  return useQuery({
    queryKey: ['inventory-suppliers', userId, companyId, 'entries', supplierId ?? ''] as const,
    queryFn: ({ signal }) => inventoryApi.listSupplierEntries(companyId, supplierId!, signal),
    enabled: Boolean(userId && companyId && supplierId),
    retry: false,
  });
}

export function useCreateSupplier(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: CreateSupplierInput) => inventoryApi.createSupplier(input),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
    },
  });
}

export function useUpdateSupplier(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ supplierId, input }: { supplierId: string; input: UpdateSupplierInput }) =>
      inventoryApi.updateSupplier(companyId, supplierId, input),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
      await invalidateInventoryAndPool(queryClient, userId, companyId);
    },
  });
}

export function useDeleteSupplier(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (supplierId: string) => inventoryApi.deleteSupplier(companyId, supplierId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
      await invalidateInventoryAndPool(queryClient, userId, companyId);
    },
  });
}

export function useCreateSupplierEntry(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ supplierId, input }: { supplierId: string; input: CreateSupplierEntryInput }) =>
      inventoryApi.createSupplierEntry(supplierId, input),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
    },
  });
}

export function useReverseSupplierEntry(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      supplierId,
      entryId,
      reason,
    }: {
      supplierId: string;
      entryId: string;
      reason: string;
    }) => inventoryApi.reverseSupplierEntry(companyId, supplierId, entryId, reason),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
    },
  });
}

export function useReturnSupplierProduct(userId: string, companyId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ supplierId, input }: { supplierId: string; input: SupplierProductReturnInput }) =>
      inventoryApi.returnSupplierProduct(supplierId, input),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['inventory-suppliers', userId, companyId] });
      await invalidateInventoryAndPool(queryClient, userId, companyId);
    },
  });
}
