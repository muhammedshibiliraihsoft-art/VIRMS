import { beforeEach, describe, expect, it, vi } from 'vitest';
import { garageApi } from '../garageApi';
import { requestApi } from '../client';

vi.mock('../client', () => ({ requestApi: vi.fn() }));
const request = vi.mocked(requestApi);
const id = '11111111-1111-4111-8111-111111111111';
const job = { id, branch_id: id, vehicle_id: id, vehicle_registration: 'KL01AB1234', vehicle_model: 'Car', branch_name: 'Central', context: 'EXTERNAL_CUSTOMER', contact_name: 'Customer', contact_phone: '', status: 'OPEN', status_version: 0, created_at: '2026-11-17T00:00:00Z' };

beforeEach(() => { sessionStorage.clear(); vi.clearAllMocks(); });

describe('Garage API', () => {
  it('checks the worker and date on a check-in salary review', async () => {
    const preview = {
      person_id: id, attendance_date: '2026-12-18', check_in_at: null,
      check_out_at: '2026-12-18T10:00:00Z', requires_review: true,
      token: 'a'.repeat(64), paid_total: '800.00', earned_total: '800.00',
      open_credit: '0.00', before_balance: '0.00', after_balance: '-400.00', additional_credit: '400.00',
    };
    const body = { person_id: id, attendance_date: '2026-12-18', action: 'CHECK_OUT' as const };
    request.mockResolvedValueOnce(preview).mockResolvedValueOnce({ ...preview, person_id: '22222222-2222-4222-8222-222222222222' });
    await expect(garageApi.previewCheckInSalary(id, body)).resolves.toEqual(preview);
    await expect(garageApi.previewCheckInSalary(id, body)).rejects.toThrow('Invalid check-in review');
  });
  it('checks the worker identity when applying a reviewed salary credit', async () => {
    const other = '22222222-2222-4222-8222-222222222222';
    request.mockResolvedValueOnce({
      credit_id: id, person_id: other, applied_amount: '100.00',
      balance_due: '0.00', open_salary_credit: '0.00', applied_at: '2026-12-18T10:00:00Z',
    });
    await expect(garageApi.applySalaryCredit(id, id, id, id, 'a'.repeat(64))).rejects.toThrow('The change may have been saved');
  });
  it('rejects an overtime salary review for a different edited rate', async () => {
    request.mockResolvedValueOnce({
      overtime_id: id, version: 1, hours: '1.00', hourly_rate: '180.00', is_void: false,
      earned_total: '1100.00', paid_total: '1100.00', open_credit: '0.00',
      before_balance: '0.00', after_balance: '-120.00', additional_credit: '120.00', token: 'a'.repeat(64),
    });
    await expect(garageApi.previewOvertimeCredit(id, id, id, {
      work_date: '2026-12-18', hours: '1.00', hourly_rate: '150.00', expected_version: 1,
    })).rejects.toThrow('did not match');
  });
  it('rejects an absence review that omits a selected worker', async () => {
    request.mockResolvedValueOnce({ attendance_date: '2026-12-18', results: [] });
    await expect(garageApi.previewAbsence(id, '2026-12-18', [id])).rejects.toThrow('did not match');
  });
  it('reads vehicle workers and preserves the save retry key after an invalid response', async () => {
    const day = { vehicle_id: id, work_date: '2026-12-18', version: 2, workers: [{ id, name: 'Worker' }] };
    request.mockResolvedValueOnce(day);
    await expect(garageApi.vehicleWorkDay(id, id, day.work_date)).resolves.toEqual(day);
    expect(request).toHaveBeenCalledWith(`tenants/${id}/labour/vehicles/${id}/work-day/?date=2026-12-18`, { signal: undefined });

    const body = { work_date: day.work_date, person_ids: [id], expected_version: 2 };
    const saved = { vehicle_id: id, work_date: day.work_date, version: 3, person_ids: [id] };
    request.mockResolvedValueOnce({ ...saved, version: 'bad' }).mockResolvedValueOnce(saved);
    await expect(garageApi.saveVehicleWorkDay(id, id, id, body)).rejects.toThrow('The change may have been saved');
    await expect(garageApi.saveVehicleWorkDay(id, id, id, body)).resolves.toEqual(saved);
    const first = request.mock.calls[1][1]?.headers as Record<string, string>;
    const retry = request.mock.calls[2][1]?.headers as Record<string, string>;
    expect(retry['Idempotency-Key']).toBe(first['Idempotency-Key']);
  });
  it('accepts an empty summary and rejects invalid counts', async () => {
    const summary = { company_id: id, branch_id: null, total_jobs: 0, open_jobs: 0, completed_jobs: 0, external_customer_jobs: 0 };
    request.mockResolvedValueOnce(summary);
    await expect(garageApi.jobSummary(id)).resolves.toEqual(summary);
    request.mockResolvedValueOnce({ ...summary, open_jobs: -1 });
    await expect(garageApi.jobSummary(id)).rejects.toThrow();
  });
  it('validates customer cost balances and retains a payment retry key after an invalid response', async () => {
    const cost = { id, actor_id: id, version: 0, description: 'Parts', amount: '50.00', paid: '10.00', refunded: '0.00', payable: '40.00', reference: 'VCH-1', created_at: '2026-11-17T00:00:00Z' };
    request.mockResolvedValueOnce({ count: 1, next: null, previous: null, results: [cost] });
    expect((await garageApi.customerCosts(id, id)).results[0].payable).toBe('40.00');
    const payment = { id, event_id: id, actor_id: id, amount: '20.00', effective_at: '2026-11-17T00:00:00Z', is_void: false };
    request.mockResolvedValueOnce({ ...payment, amount: 'invalid' }).mockResolvedValueOnce(payment);
    const body = { account_id: id, amount: '20.00' };
    await expect(garageApi.payCustomerCost(id, id, id, id, body)).rejects.toThrow('The change may have been saved');
    await garageApi.payCustomerCost(id, id, id, id, body);
    expect((request.mock.calls[2][1]?.headers as Record<string, string>)['Idempotency-Key']).toBe((request.mock.calls[1][1]?.headers as Record<string, string>)['Idempotency-Key']);
  });
  it('posts typed customer refunds and retains retry identity until response validation succeeds', async () => {
    const refund = { id, event_id: id, actor_id: id, amount: '30.00', applied_amount: '20.00', excess_amount: '10.00', income_event_id: id, effective_at: '2026-11-18T00:00:00Z' };
    request.mockResolvedValueOnce({ ...refund, applied_amount: 'invalid' }).mockResolvedValueOnce(refund);
    const body = { account_id: id, amount: '30.00', excess_income_category_id: id, excess_income_description: 'Workshop overpayment' };
    await expect(garageApi.refundCustomerCost(id, id, id, id, body)).rejects.toThrow('The change may have been saved');
    await garageApi.refundCustomerCost(id, id, id, id, body);
    expect(request.mock.calls[0][0]).toBe(`tenants/${id}/garage/jobs/${id}/customer-costs/${id}/refunds/`);
    expect((request.mock.calls[0][1]?.headers as Record<string, string>)['Idempotency-Key']).toBe((request.mock.calls[1][1]?.headers as Record<string, string>)['Idempotency-Key']);
    request.mockResolvedValueOnce({ count: 1, next: null, previous: null, results: [refund] });
    expect((await garageApi.customerCostRefunds(id, id, id)).results[0].excess_amount).toBe('10.00');
  });
  it('rejects malformed server responses before rendering', async () => {
    request.mockResolvedValueOnce({ count: 1, next: null, previous: null, results: [{ ...job, status: 'INVALID' }] });
    await expect(garageApi.jobs(id)).rejects.toThrow('Invalid Garage Job response');
  });

  it('reads Company-scoped jobs using the current page', async () => {
    request.mockResolvedValueOnce({ count: 1, next: null, previous: null, results: [job] });
    expect((await garageApi.jobs(id, 2)).results[0].id).toBe(id);
    expect(request).toHaveBeenCalledWith(`tenants/${id}/garage/jobs/?page=2`, { signal: undefined });
  });
  it('rejects invalid status history transitions', async () => {
    request.mockResolvedValueOnce({ count: 1, next: null, previous: null, results: [{ version: 1, from_status: 'OPEN', to_status: 'OPEN', actor_id: id, created_at: '2026-11-17T00:00:00Z' }] });
    await expect(garageApi.statusHistory(id, id)).rejects.toThrow('Invalid Garage status history response');
  });

  it('reuses the idempotency key after an uncertain Job creation', async () => {
    request.mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(job);
    const body = { vehicle_id: id, branch_id: id, context: 'EXTERNAL_CUSTOMER', contact_name: 'Customer' };
    await expect(garageApi.createJob(id, id, body)).rejects.toThrow('network');
    await garageApi.createJob(id, id, body);
    const first = request.mock.calls[0][1]?.headers as Record<string, string>;
    const retry = request.mock.calls[1][1]?.headers as Record<string, string>;
    expect(first['Idempotency-Key']).toBeTruthy();
    expect(retry['Idempotency-Key']).toBe(first['Idempotency-Key']);
  });

  it('reuses the receipt key when a successful response has invalid shape', async () => {
    const receipt = { id, event_id: id, actor_id: id, amount: '20.00', reference: 'receipt-1', effective_at: '2026-11-17T00:00:00Z' };
    request.mockResolvedValueOnce({ ...receipt, amount: 'invalid' }).mockResolvedValueOnce(receipt);
    const body = { account_id: id, amount: '20.00', reference: 'receipt-1' };
    await expect(garageApi.receipt(id, id, id, body)).rejects.toThrow('The change may have been saved');
    await garageApi.receipt(id, id, id, body);
    const first = request.mock.calls[0][1]?.headers as Record<string, string>;
    const retry = request.mock.calls[1][1]?.headers as Record<string, string>;
    expect(retry['Idempotency-Key']).toBe(first['Idempotency-Key']);
    request.mockResolvedValueOnce(receipt);
    await garageApi.receipt(id, id, id, body);
    const nextIntent = request.mock.calls[2][1]?.headers as Record<string, string>;
    expect(nextIntent['Idempotency-Key']).not.toBe(first['Idempotency-Key']);
  });

  it('reads the read-only print projection and refuses a non-customer Job', async () => {
    const charge = { id, version: 1, amount: '100.00', reason: '', reference: 'BILL-1', actor_id: id, created_at: '2026-11-17T00:00:00Z' };
    const cost = { id, version: 0, description: 'Parts', amount: '10.00', paid: '0.00', refunded: '0.00', payable: '10.00', reference: 'VCH-1', actor_id: id, created_at: '2026-11-17T00:00:00Z' };
    const receipt = { id, event_id: id, actor_id: id, amount: '40.00', reference: 'RCPT-1', effective_at: '2026-11-17T00:00:00Z', is_void: false, account_label: 'Cash' };
    const projection = { ...job, company_name: 'Garage North', customer_charge: '100.00', charge_version: 1, received: '40.00', outstanding: '60.00', customer_cost_total: '10.00', charges: [charge], costs: [cost], receipts: [receipt] };
    request.mockResolvedValueOnce(projection);
    const data = await garageApi.printJob(id, id);
    expect(data.company_name).toBe('Garage North');
    expect(data.charges[0].reference).toBe('BILL-1');
    expect(data.receipts[0].account_label).toBe('Cash');
    expect(request).toHaveBeenCalledWith(`tenants/${id}/garage/jobs/${id}/print/`, { signal: undefined });
    request.mockResolvedValueOnce({ ...projection, context: 'STOCK' });
    await expect(garageApi.printJob(id, id)).rejects.toThrow('Invalid Garage print response');
  });

  it('validates Labour payment identity and amount before displaying it', async () => {    request.mockResolvedValueOnce({ count: 1, next: null, previous: null, results: [{ id, event_id: id, actor_id: id, amount: '20.00', effective_at: '2026-11-17T00:00:00Z', note: '' }] });
    expect((await garageApi.payments(id, id)).results[0].amount).toBe('20.00');
    request.mockResolvedValueOnce({ count: 1, next: null, previous: null, results: [{ id, event_id: id, actor_id: id, amount: '20.001', effective_at: '', note: '' }] });
    await expect(garageApi.payments(id, id)).rejects.toThrow('Invalid Labour payment response.');
  });
  it('retains the Labour payment retry key until response validation succeeds', async () => {
    const payment = { id, event_id: id, actor_id: id, amount: '20.00', effective_at: '2026-11-17T00:00:00Z', note: '' };
    request.mockResolvedValueOnce({ ...payment, event_id: 'bad' }).mockResolvedValueOnce(payment);
    const body = { account_id: id, amount: '20.00', effective_at: '2026-11-17T00:00:00Z', note: '' };
    await expect(garageApi.payPerson(id, id, id, body)).rejects.toThrow('The change may have been saved');
    await garageApi.payPerson(id, id, id, body);
    expect((request.mock.calls[1][1]?.headers as Record<string, string>)['Idempotency-Key']).toBe((request.mock.calls[0][1]?.headers as Record<string, string>)['Idempotency-Key']);
  });

  it('validates companyPoolSummary fields including nullable running capital and negative net result', async () => {
    const summary = {
      company_id: id,
      branch_id: null,
      running_capital_contributed: '15000.00',
      running_capital_recovered: '5000.00',
      running_capital_outstanding: '10000.00',
      customer_vehicle_count: 4,
      open_customer_jobs: 2,
      completed_customer_jobs: 2,
      garage_billed_total: '24000.00',
      garage_received_total: '18000.00',
      garage_outstanding_total: '6000.00',
      garage_direct_costs_total: '4500.00',
      labour_paid_total: '3500.00',
      company_expenses_total: '2000.00',
      recognized_income: '24000.00',
      recognized_expense: '25000.00',
      net_accounting_result: '-1000.00',
      inventory_fifo_value: '12500.00',
      cash_bank_balance: '85000.00',
    };
    request.mockResolvedValueOnce(summary);
    await expect(garageApi.companyPoolSummary(id)).resolves.toEqual(summary);
    expect(request).toHaveBeenCalledWith(`tenants/${id}/garage/company-pool-summary/`, { signal: undefined });

    request.mockResolvedValueOnce({ ...summary, running_capital_outstanding: null });
    await expect(garageApi.companyPoolSummary(id)).resolves.toMatchObject({ running_capital_outstanding: null });

    request.mockResolvedValueOnce({ ...summary, open_customer_jobs: -1 });
    await expect(garageApi.companyPoolSummary(id)).rejects.toThrow('Invalid Company Pool summary open_customer_jobs.');

    request.mockResolvedValueOnce({
      ...summary,
      investor_overdraft_outstanding: '38300.00',
      total_company_capital_deployed: '48300.00',
    });
    await expect(garageApi.companyPoolSummary(id)).resolves.toMatchObject({
      investor_overdraft_outstanding: '38300.00',
      total_company_capital_deployed: '48300.00',
    });

    request.mockResolvedValueOnce({ ...summary, investor_overdraft_outstanding: 'bad' });
    await expect(garageApi.companyPoolSummary(id)).rejects.toThrow('Invalid Company Pool summary investor_overdraft_outstanding.');
  });

  it('validates labour salarySummary and dailyAttendance responses', async () => {
    const personRow = {
      id,
      branch_id: id,
      branch_name: 'Central',
      name: 'Ramesh',
      phone: '',
      wage_type: 'DAILY',
      wage_rate: '800.00',
      earned_total: '800.00',
      paid_total: '0.00',
      balance_due: '800.00',
      is_active: true,
      status_version: 0,
      created_at: '2026-12-01T00:00:00Z',
      updated_at: '2026-12-01T00:00:00Z',
    };
    request.mockResolvedValueOnce({
      month: '2026-12',
      period_start: '2026-12-01',
      period_end: '2026-12-31',
      today_date: '2026-12-14',
      active_workers: 1,
      total_workers: 1,
      today_present_count: 1,
      today_half_day_count: 0,
      today_absent_count: 0,
      today_unmarked_count: 0,
      period_earned_total: '800.00',
      period_paid_total: '0.00',
      total_balance_due: '800.00',
      total_advance_balance: '0.00',
      workers: [personRow],
    });
    const sum = await garageApi.salarySummary(id, { month: '2026-12' });
    expect(sum.total_balance_due).toBe('800.00');
    expect(request).toHaveBeenCalledWith(`tenants/${id}/labour/salary-summary/?month=2026-12`, { signal: undefined });

    request.mockResolvedValueOnce({
      attendance_date: '2026-12-14',
      results: [{ person: personRow, attendance: null }],
    });
    const daily = await garageApi.dailyAttendance(id, { date: '2026-12-14' });
    expect(daily.results[0].person.name).toBe('Ramesh');
  });
});
