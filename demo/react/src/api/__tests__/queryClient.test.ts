import { describe, expect, it } from 'vitest';
import { ApiError } from '../apiError';
import { createVirmsQueryClient } from '../queryClient';

describe('TanStack Query safety defaults', () => {
  it('configures quota-safe staleTime, gcTime, and focus refetch defaults', () => {
    const client = createVirmsQueryClient();
    const defaults = client.getDefaultOptions().queries;
    expect(defaults?.staleTime).toBe(120_000);
    expect(defaults?.gcTime).toBe(600_000);
    expect(defaults?.refetchOnWindowFocus).toBe(false);
    expect(defaults?.refetchOnReconnect).toBe(false);
    client.clear();
  });

  it('fails fast on 401/403/404/429 and retries transient network/5xx reads once', () => {
    const client = createVirmsQueryClient();
    const retry = client.getDefaultOptions().queries?.retry as (count: number, error: unknown) => boolean;
    const delay = client.getDefaultOptions().queries?.retryDelay as (count: number, error: unknown) => number;
    expect(typeof retry).toBe('function');

    for (const status of [401, 403, 404, 429]) {
      expect(retry(0, new ApiError({ message: 'No retry', status, retryAfterMs: 3500 }))).toBe(false);
    }

    expect(retry(0, new ApiError({ message: 'Transient', status: 503, retryAfterMs: 3500 }))).toBe(true);
    expect(retry(1, new ApiError({ message: 'Transient', status: 503, retryAfterMs: 3500 }))).toBe(false);
    expect(retry(0, new ApiError({ message: 'Offline', status: 0, code: 'network_error' }))).toBe(true);
    expect(delay(0, new ApiError({ message: 'Wait', status: 503, retryAfterMs: 3500 }))).toBe(3500);
    client.clear();
  });

  it('never retries mutations', () => {
    const client = createVirmsQueryClient();
    expect(client.getDefaultOptions().mutations?.retry).toBe(false);
    client.clear();
  });
});
