import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { VehicleRegisterRow } from '../../../api/phase5Api';
import { VehicleWorkModal } from '../VehicleWorkModal';

const api = vi.hoisted(() => ({
  vehicleWorkDay: vi.fn(),
  vehicleWorkSummary: vi.fn(),
  vehicleWorkHistory: vi.fn(),
  dailyAttendance: vi.fn(),
  saveVehicleWorkDay: vi.fn(),
}));
const vehicleRegisterMock = vi.hoisted(() => vi.fn());
vi.mock('../../../api/garageApi', () => ({ garageApi: api }));
vi.mock('../../../api/phase5Api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/phase5Api')>();
  return {
    ...actual,
    phase5Api: {
      ...actual.phase5Api,
      vehicleRegister: vehicleRegisterMock,
    },
  };
});

const vehicle = {
  id: '11111111-1111-4111-8111-111111111111',
  registration: 'KL01AA1001',
  model: 'Car',
  branch_name: 'Main',
} as VehicleRegisterRow;
const present = { id: '22222222-2222-4222-8222-222222222222', name: 'Ali', branch_name: 'Main' };
const arsal = { id: '44444444-4444-4444-8444-444444444444', name: 'ARSAL', branch_name: 'Main' };
const absent = { id: '33333333-3333-4333-8333-333333333333', name: 'Manu', branch_name: 'Main' };

beforeEach(() => {
  vi.clearAllMocks();
  api.vehicleWorkDay.mockResolvedValue({ vehicle_id: vehicle.id, work_date: '2026-12-18', version: 0, workers: [] });
  api.vehicleWorkSummary.mockResolvedValue({ vehicle_id: vehicle.id, worker_count: 1, work_days: 1, worker_days: 1 });
  api.dailyAttendance.mockResolvedValue({ results: [
    { person: present, attendance: { status: 'PRESENT' } },
    { person: arsal, attendance: { status: 'PRESENT' } },
    { person: absent, attendance: { status: 'ABSENT' } },
  ] });
  api.vehicleWorkHistory.mockResolvedValue({ results: [], previous: null, next: null, count: 0 });
  api.saveVehicleWorkDay.mockResolvedValue({ vehicle_id: vehicle.id, work_date: '2026-12-18', version: 1, person_ids: [present.id] });
});

describe('VehicleWorkModal', () => {
  it('opens in clean view mode showing only vehicle and assigned workers, then switches to edit on Edit click', async () => {
    api.vehicleWorkDay.mockResolvedValueOnce({
      vehicle_id: vehicle.id,
      work_date: '2026-12-22',
      version: 2,
      workers: [{ id: arsal.id, name: 'ARSAL' }],
    });
    const user = userEvent.setup();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <VehicleWorkModal companyId="company" userId="user" initialVehicle={vehicle} initialDate="2026-12-22" canWrite onClose={vi.fn()} />
      </QueryClientProvider>,
    );

    const dialog = screen.getByRole('dialog', { name: 'Vehicle workers' });
    expect(await within(dialog).findByText('ARSAL')).toBeInTheDocument();
    expect(within(dialog).getByText('22-12-2026')).toBeInTheDocument();
    expect(within(dialog).queryByText('Ali')).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText('Date')).not.toBeInTheDocument();
    expect(within(dialog).queryByRole('button', { name: '+ Mark attendance' })).not.toBeInTheDocument();
    expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument();
    expect(api.vehicleWorkSummary).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole('button', { name: 'Edit' }));
    expect(await within(dialog).findByLabelText('Date')).toBeInTheDocument();
    expect(await within(dialog).findByRole('checkbox', { name: /ARSAL/ })).toBeChecked();
    expect(within(dialog).getByRole('checkbox', { name: /Ali/ })).not.toBeChecked();

    await user.click(within(dialog).getByRole('button', { name: 'Back' }));
    expect(within(dialog).queryByLabelText('Date')).not.toBeInTheDocument();
    expect(within(dialog).getByText('ARSAL')).toBeInTheDocument();
  });

  it('hides the Edit button for read-only users in clean view mode', async () => {
    api.vehicleWorkDay.mockResolvedValueOnce({
      vehicle_id: vehicle.id,
      work_date: '2026-12-22',
      version: 1,
      workers: [{ id: arsal.id, name: 'ARSAL' }],
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <VehicleWorkModal companyId="company" userId="user" initialVehicle={vehicle} initialDate="2026-12-22" canWrite={false} onClose={vi.fn()} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText('ARSAL')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Edit/i })).not.toBeInTheDocument();
  });

  it('keeps the selected day open while a worker save is pending and returns to view mode after saving', async () => {
    let finish: (value: unknown) => void = () => {};
    api.saveVehicleWorkDay.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const user = userEvent.setup();
    const onClose = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidateSpy = vi.spyOn(client, 'invalidateQueries');
    render(<QueryClientProvider client={client}><VehicleWorkModal companyId="company" userId="user" initialVehicle={vehicle} initialMode="edit" canWrite onClose={onClose} /></QueryClientProvider>);
    await user.click(await screen.findByRole('checkbox', { name: /Ali/ }));
    await user.click(screen.getByRole('button', { name: 'Save workers' }));
    expect(screen.getByRole('button', { name: 'Close vehicle workers' })).toBeDisabled();
    expect(screen.getByLabelText('Date')).toBeDisabled();
    await user.keyboard('{Escape}');
    expect(onClose).not.toHaveBeenCalled();
    finish({ vehicle_id: vehicle.id, work_date: '2026-12-18', version: 1, person_ids: [present.id] });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Close vehicle workers' })).toBeEnabled());
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['labour-recent', 'user', 'company'] });
    await waitFor(() => expect(screen.queryByLabelText('Date')).not.toBeInTheDocument());
  });

  it('shows only attending workers and saves the selected worker with the loaded version', async () => {
    const user = userEvent.setup();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><VehicleWorkModal companyId="company" userId="user" initialVehicle={vehicle} initialMode="edit" canWrite onClose={vi.fn()} /></QueryClientProvider>);
    const dialog = screen.getByRole('dialog', { name: 'Vehicle workers' });
    expect(await within(dialog).findByText('Ali')).toBeInTheDocument();
    expect(within(dialog).queryByText('Manu')).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole('checkbox', { name: /Ali/ }));
    await user.click(within(dialog).getByRole('button', { name: 'Save workers' }));
    await waitFor(() => expect(api.saveVehicleWorkDay).toHaveBeenCalledWith('company', 'user', vehicle.id, {
      work_date: '2026-12-18', person_ids: [present.id], expected_version: 0,
    }));
  });

  it('allows a read-only user to inspect edit mode without a save button', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><VehicleWorkModal companyId="company" userId="user" initialVehicle={vehicle} initialMode="edit" canWrite={false} onClose={vi.fn()} /></QueryClientProvider>);
    expect(await screen.findByText('Ali')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Ali/ })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save workers' })).not.toBeInTheDocument();
  });

  it('switches between Customer Vehicle and Stock Vehicle before choosing a vehicle', async () => {
    vehicleRegisterMock.mockImplementation(async (_companyId: string, params: { context: string }) => ({
      count: 1,
      previous: null,
      next: null,
      results: [
        params.context === 'stock'
          ? { id: 'stock-1', registration: 'KL11ST0001', model: 'Innova', branch_name: 'Main', type: 'Stock / Investor' }
          : { id: 'cust-1', registration: 'KL11CU0001', model: 'Swift', branch_name: 'Main', type: 'Customer' },
      ],
    }));
    const user = userEvent.setup();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <VehicleWorkModal companyId="company" userId="user" canWrite onClose={vi.fn()} />
      </QueryClientProvider>,
    );

    await waitFor(() =>
      expect(vehicleRegisterMock).toHaveBeenCalledWith(
        'company',
        { page: 1, search: '', context: 'customer' },
        expect.anything(),
      ),
    );
    expect(screen.getByRole('tab', { name: 'Customer Vehicle' })).toHaveAttribute('aria-selected', 'true');

    await user.click(screen.getByRole('tab', { name: 'Stock Vehicle' }));
    await waitFor(() =>
      expect(vehicleRegisterMock).toHaveBeenCalledWith(
        'company',
        { page: 1, search: '', context: 'stock' },
        expect.anything(),
      ),
    );
    expect(screen.getByRole('tab', { name: 'Stock Vehicle' })).toHaveAttribute('aria-selected', 'true');
  });
});
