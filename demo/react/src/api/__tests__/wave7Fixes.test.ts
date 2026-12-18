import { beforeEach, describe, expect, it, vi } from 'vitest';
import { normalizeApiError } from '../apiError';
import { accountingEvents } from '../accountingApi';
import { inventoryApi } from '../inventoryApi';
import { requestApi } from '../client';
import { istDateString, istDateTimeLocal, istLocalToIso } from '../../utils/istDate';
import { formatPaiseDecimal, parseStrictPaise } from '../../utils/money';
import { compressImageToWebp } from '../../utils/imageCompression';

vi.mock('../client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../client')>();
  return {
    ...actual,
    requestApi: vi.fn(),
  };
});

const mockedRequest = vi.mocked(requestApi);

const ids = {
  company: '11111111-1111-4111-8111-111111111111',
  branch: '22222222-2222-4222-8222-222222222222',
  product: '33333333-3333-4333-8333-333333333333',
  actor: '44444444-4444-4444-8444-444444444444',
  event: '55555555-5555-4555-8555-555555555555',
};

describe('Wave 7 API contract, idempotency, IST date, money, and image fixes', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
  });

  it('extracts DRF top-level field validation errors from api_exception_handler payloads', () => {
    const err = normalizeApiError(
      400,
      {
        request_id: 'req-123',
        code: 'http_400',
        registration: ['Vehicle with this registration already exists.'],
        amount: 'Must be positive.',
      },
      new Headers(),
      'fallback-req',
    );
    expect(err.code).toBe('http_400');
    expect(err.requestId).toBe('req-123');
    expect(err.fieldErrors).toEqual({
      registration: ['Vehicle with this registration already exists.'],
      amount: ['Must be positive.'],
    });
  });

  it('accepts VEHICLE_COMPANY_LOSS events in accountingEvents parser', async () => {
    mockedRequest.mockResolvedValueOnce({
      count: 1,
      next: null,
      previous: null,
      results: [
        {
          id: ids.event,
          company_id: ids.company,
          branch_id: ids.branch,
          branch_name: 'Main',
          event_type: 'VEHICLE_COMPANY_LOSS',
          amount: '1500.00',
          currency: 'INR',
          category_id: null,
          category_name: null,
          description: 'Confirmed company share of loss',
          source_reference: 'RES-1',
          effective_at: '2026-12-18T05:00:00Z',
          recorded_at: '2026-12-18T05:00:00Z',
          actor_id: ids.actor,
          effect_sign: -1,
          reversal_of_id: null,
          replaces_event_id: null,
        },
      ],
    });
    const res = await accountingEvents(ids.company, { eventType: 'VEHICLE_COMPANY_LOSS' });
    expect(res.results).toHaveLength(1);
    expect(res.results[0].event_type).toBe('VEHICLE_COMPANY_LOSS');
  });

  it('reuses deterministic Idempotency-Key across failed inventoryApi retries and clears on success', async () => {
    const product = {
      id: ids.product,
      company_id: ids.company,
      branch_id: ids.branch,
      name: 'Filter',
      sku: 'FIL-1',
      unit: 'pcs',
      purchase_price: '200.00',
      retail_price: '350.00',
      margin: '150.00',
      default_fitting_charge: '50.00',
      stock_qty: '4.00',
      is_active: true,
      created_at: '2026-12-18T00:00:00Z',
      updated_at: '2026-12-18T00:00:00Z',
    };
    const input = {
      company_id: ids.company,
      branch_id: ids.branch,
      name: 'Filter',
      sku: 'FIL-1',
      unit: 'pcs',
      purchase_price: '200.00',
      retail_price: '350.00',
      default_fitting_charge: '50.00',
      opening_stock: '4.00',
    };

    mockedRequest.mockRejectedValueOnce(new Error('Network timeout'));
    await expect(inventoryApi.createProduct(input)).rejects.toThrow('Network timeout');
    const firstKey = (mockedRequest.mock.calls[0]?.[1]?.headers as Record<string, string>)['Idempotency-Key'];
    expect(firstKey).toBeTruthy();

    mockedRequest.mockResolvedValueOnce(product);
    await inventoryApi.createProduct(input);
    const retryKey = (mockedRequest.mock.calls[1]?.[1]?.headers as Record<string, string>)['Idempotency-Key'];
    expect(retryKey).toBe(firstKey);

    mockedRequest.mockResolvedValueOnce(product);
    await inventoryApi.createProduct(input);
    const freshKey = (mockedRequest.mock.calls[2]?.[1]?.headers as Record<string, string>)['Idempotency-Key'];
    expect(freshKey).toBeTruthy();
    expect(freshKey).not.toBe(firstKey);
  });

  it('formats and converts dates strictly in Asia/Kolkata without UTC day shifts', () => {
    // 2026-12-17T20:00:00Z is 2026-12-18 01:30 IST (before 05:30 IST cutoff)
    expect(istDateString('2026-12-17T20:00:00Z')).toBe('2026-12-18');
    expect(istDateTimeLocal('2026-12-17T20:00:00Z')).toBe('2026-12-18T01:30');
    expect(istLocalToIso('2026-12-18T01:30')).toBe('2026-12-17T20:00:00.000Z');
  });

  it('computes paise amounts without IEEE-754 floating-point drift', () => {
    const a = parseStrictPaise('0.10');
    const b = parseStrictPaise('0.20');
    expect(a).toBe(10n);
    expect(b).toBe(20n);
    expect(formatPaiseDecimal((a ?? 0n) + (b ?? 0n))).toBe('0.30');
  });

  it('rejects unsupported original fallback formats when canvas compression is unavailable', async () => {
    const origCreateBitmap = globalThis.createImageBitmap;
    globalThis.createImageBitmap = vi.fn().mockResolvedValue({
      width: 100,
      height: 100,
      close: vi.fn(),
    }) as unknown as typeof createImageBitmap;
    const ctxMock = { imageSmoothingEnabled: true, imageSmoothingQuality: 'high', drawImage: vi.fn() };
    const origCreateElement = document.createElement.bind(document);
    const createElementSpy = vi.spyOn(document, 'createElement').mockImplementation(((tag: string) => {
      if (tag === 'canvas') {
        return {
          width: 0,
          height: 0,
          getContext: () => ctxMock,
          toBlob: (cb: (b: Blob | null) => void) => cb(null),
        } as unknown as HTMLCanvasElement;
      }
      return origCreateElement(tag);
    }) as typeof document.createElement);

    try {
      const heicFile = new File([new Uint8Array(100)], 'photo.heic', { type: 'image/heic' });
      await expect(compressImageToWebp(heicFile)).rejects.toThrow(/JPG, PNG, or WebP/);
    } finally {
      createElementSpy.mockRestore();
      globalThis.createImageBitmap = origCreateBitmap;
    }
  });
});
