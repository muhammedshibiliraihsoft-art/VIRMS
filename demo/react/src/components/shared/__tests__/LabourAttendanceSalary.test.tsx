import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LabourWorkspace } from '../LabourWorkspace';
import { garageApi } from '../../../api/garageApi';
import { accountingAccounts } from '../../../api/accountingApi';

vi.mock('../../../auth/AuthContext', () => ({
  useAuth: () => ({
    status: 'authenticated',
    user: { id: 'user' },
    currentCompany: { id: 'company', roles: ['accountant'] },
  }),
}));

vi.mock('../../../api/queries', () => ({
  hasCompanyBranchReadRole: () => true,
  useCompanyModuleStates: () => ({
    isSuccess: true,
    data: {
      modules: [
        { code: 'labour', state: 'enabled' },
        { code: 'accounting', state: 'enabled' },
      ],
    },
  }),
}));

vi.mock('../../../api/authApi', () => ({
  authApi: {
    branches: vi.fn().mockResolvedValue({ previous: null, next: null, results: [{ id: 'branch', name: 'Central' }] }),
  },
}));

vi.mock('../../../api/garageApi', () => ({
  garageApi: {
    people: vi.fn(),
    payments: vi.fn(),
    createPerson: vi.fn(),
    updatePerson: vi.fn(),
    setPersonStatus: vi.fn(),
    payPerson: vi.fn(),
    dailyAttendance: vi.fn(),
    personAttendance: vi.fn(),
    bulkMarkAttendance: vi.fn(),
    salarySummary: vi.fn(),
  },
}));

vi.mock('../../../api/accountingApi', () => ({ accountingAccounts: vi.fn() }));

const dailyWorker = {
  id: 'person-daily',
  branch_id: 'branch',
  branch_name: 'Central',
  name: 'Ramesh',
  phone: '9999900001',
  role_label: 'Mechanic',
  wage_type: 'DAILY' as const,
  wage_rate: '800.00',
  face_enrolled: false,
  face_subject_ref: '',
  earned_total: '1600.00',
  paid_total: '500.00',
  balance_due: '1100.00',
  is_active: true,
  status_version: 0,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

const hourlyWorker = {
  ...dailyWorker,
  id: 'person-hourly',
  name: 'Suresh',
  role_label: 'Painter',
  wage_type: 'HOURLY' as const,
  wage_rate: '150.00',
  face_enrolled: true,
  face_subject_ref: 'FACE-02',
  earned_total: '1200.00',
  paid_total: '1500.00',
  balance_due: '-300.00',
};

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <LabourWorkspace />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(garageApi.people).mockResolvedValue({
    count: 2,
    previous: null,
    next: null,
    results: [dailyWorker, hourlyWorker],
  } as never);
  vi.mocked(garageApi.salarySummary).mockResolvedValue({
    month: '2026-12',
    period_start: '2026-12-01',
    period_end: '2026-12-31',
    today_date: '2026-12-14',
    active_workers: 2,
    total_workers: 2,
    today_present_count: 1,
    today_half_day_count: 0,
    today_absent_count: 0,
    today_unmarked_count: 1,
    period_earned_total: '2800.00',
    period_paid_total: '2000.00',
    total_balance_due: '1100.00',
    total_advance_balance: '300.00',
    workers: [dailyWorker, hourlyWorker],
  });
  vi.mocked(garageApi.dailyAttendance).mockResolvedValue({
    attendance_date: '2026-12-14',
    results: [
      { person: dailyWorker, attendance: null },
      { person: hourlyWorker, attendance: null },
    ],
  });
  vi.mocked(garageApi.personAttendance).mockResolvedValue({ count: 0, previous: null, next: null, results: [] });
  vi.mocked(garageApi.payments).mockResolvedValue({ count: 0, previous: null, next: null, results: [] });
  vi.mocked(accountingAccounts).mockResolvedValue([{ id: 'acc-1', label: 'Main Cash', account_type: 'CASH', is_active: true }]);
});

describe('Labour attendance & salary workspace', () => {
  it('displays salary summary KPIs, worker wage badges, and pre-fills balance due on Pay Salary', async () => {
    vi.mocked(garageApi.payPerson).mockResolvedValue({ id: 'pay-1', event_id: 'ev-1', actor_id: 'user', amount: '1100.00', effective_at: '2026-12-14T10:00:00Z', note: '' });
    renderView();

    const kpi = await screen.findByRole('region', { name: 'Labour salary summary' });
    expect(kpi).toHaveTextContent('₹2,800.00');
    expect(kpi).toHaveTextContent('₹1,100.00');

    expect(screen.getByText(/₹800\.00 \/ day/)).toBeInTheDocument();
    expect(screen.getByText(/₹150\.00 \/ hr/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Pay Salary' }));
    const amountInput = await screen.findByLabelText('Amount') as HTMLInputElement;
    expect(amountInput.value).toBe('1100.00');

    await screen.findByRole('option', { name: 'Main Cash · CASH' });
    fireEvent.change(screen.getByLabelText('Cash / Bank account'), { target: { value: 'acc-1' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Record payment' })[1]);

    await waitFor(() =>
      expect(garageApi.payPerson).toHaveBeenCalledWith(
        'company',
        'user',
        'person-daily',
        expect.objectContaining({ account_id: 'acc-1', amount: '1100.00' }),
      ),
    );
  });

  it('marks daily manual attendance for daily and hourly workers and saves in one bulk call', async () => {
    vi.mocked(garageApi.bulkMarkAttendance).mockResolvedValue({
      attendance_date: '2026-12-14',
      marked_count: 2,
      results: [],
    });
    renderView();

    fireEvent.click(await screen.findByRole('button', { name: 'Daily Attendance' }));
    expect(await screen.findByRole('region', { name: 'Daily attendance roll-call' })).toBeInTheDocument();

    fireEvent.click(await screen.findByRole('button', { name: 'Mark All Present' }));
    const hoursInput = screen.getByLabelText('Hours for Suresh') as HTMLInputElement;
    expect(hoursInput.value).toBe('8.00');
    fireEvent.change(hoursInput, { target: { value: '9.5' } });

    fireEvent.click(screen.getByRole('button', { name: 'Save Attendance (2)' }));

    await waitFor(() =>
      expect(garageApi.bulkMarkAttendance).toHaveBeenCalledWith(
        'company',
        'user',
        expect.objectContaining({
          source: 'MANUAL',
          entries: expect.arrayContaining([
            expect.objectContaining({ person_id: 'person-daily', status: 'PRESENT' }),
            expect.objectContaining({ person_id: 'person-hourly', status: 'PRESENT', worked_hours: '9.50' }),
          ]),
        }),
      ),
    );
    expect(await screen.findByText(/Saved attendance for 2 workers/)).toBeInTheDocument();
  });
});
