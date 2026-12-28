import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { downloadBinaryApi, requestApi } from './client';

export interface ReportColumn {
  key: string;
  label: string;
  align: 'left' | 'center' | 'right';
  format: 'text' | 'currency' | 'number';
  group?: string;
}

export interface ReportSummaryCard {
  label: string;
  value: string;
}

export interface ReportPagination {
  page: number;
  page_size: number;
  total_count: number;
  total_pages: number;
  exported?: boolean;
}

export interface LiveReportResponse {
  report_key: string;
  name: string;
  description: string;
  generated_at: string;
  filters: {
    branch_id: string | null;
    branch_name: string;
    from_date: string | null;
    to_date: string | null;
    search: string;
    entry_type?: string;
    investor_id?: string | null;
    investor_label?: string;
    detail_mode?: string;
  };
  summary: ReportSummaryCard[];
  columns: ReportColumn[];
  rows: Array<Record<string, string | number | null>>;
  sections?: Array<{
    title: string;
    subtitle?: string;
    columns: ReportColumn[];
    rows: Array<Record<string, string | number | null>>;
    totals?: Record<string, string | number | null> | null;
  }>;
  totals?: Record<string, string | number | null> | null;
  pagination: ReportPagination;
}

export interface ReportQueryParams {
  userId?: string;
  companyId: string;
  reportKey: string;
  branchId?: string;
  fromDate?: string;
  toDate?: string;
  search?: string;
  entryType?: 'all' | 'income' | 'expense';
  investorId?: string;
  detailMode?: 'summary' | 'detailed';
  page?: number;
  pageSize?: number;
  exportAll?: boolean;
  enabled?: boolean;
}

export function buildReportQueryString(params: ReportQueryParams, extra: Record<string, string> = {}): string {
  const query = new URLSearchParams();
  if (params.branchId && params.branchId !== 'all') {
    query.set('branch_id', params.branchId);
  }
  if (params.fromDate) query.set('from_date', params.fromDate);
  if (params.toDate) query.set('to_date', params.toDate);
  if (params.search?.trim()) query.set('search', params.search.trim());
  if (params.entryType && params.entryType !== 'all') query.set('entry_type', params.entryType);
  if (params.investorId && params.investorId !== 'all') query.set('investor_id', params.investorId);
  if (params.detailMode) query.set('detail_mode', params.detailMode);
  if (params.page) query.set('page', String(params.page));
  if (params.pageSize) query.set('page_size', String(params.pageSize));
  if (params.exportAll) query.set('export', 'true');
  for (const [k, v] of Object.entries(extra)) {
    query.set(k, v);
  }
  return query.toString();
}

export async function fetchTenantReport(
  params: ReportQueryParams,
  signal?: AbortSignal,
): Promise<LiveReportResponse> {
  const qs = buildReportQueryString(params);
  const slug = encodeURIComponent(params.reportKey);
  return requestApi<LiveReportResponse>(
    `tenants/${params.companyId}/reports/${slug}/${qs ? `?${qs}` : ''}`,
    { signal },
  );
}

export async function downloadTenantReportXlsx(params: ReportQueryParams): Promise<void> {
  const qs = buildReportQueryString({ ...params, exportAll: true }, { export_format: 'xlsx' });
  const slug = encodeURIComponent(params.reportKey);
  const safeName = params.reportKey.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'report';
  return downloadBinaryApi(`tenants/${params.companyId}/reports/${slug}/?${qs}`, `${safeName}.xlsx`);
}

export function useReportQuery(params: ReportQueryParams) {
  return useQuery({
    queryKey: [
      'tenants',
      params.userId ?? 'anonymous',
      params.companyId,
      'reports',
      params.reportKey,
      params.branchId ?? 'all',
      params.fromDate ?? '',
      params.toDate ?? '',
      params.search ?? '',
      params.entryType ?? 'all',
      params.investorId ?? 'all',
      params.detailMode ?? 'summary',
      params.page ?? 1,
      params.pageSize ?? 50,
    ],
    queryFn: ({ signal }) => fetchTenantReport(params, signal),
    enabled: Boolean(params.companyId && params.reportKey) && (params.enabled ?? true),
    placeholderData: keepPreviousData,
    retry: false,
  });
}
