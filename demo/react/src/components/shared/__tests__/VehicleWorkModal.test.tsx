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
vi.mock('../../../api/garageApi', () => ({ garageApi: api }));

const vehicle = {
  id: '11111111-1111-4111-8111-111111111111',
  registration: 'KL01AA1001',
  model: 'Car',
  branch_name: 'Main',
} as VehicleRegisterRow;
const present = { id: '22222222-2222-4222-8222-222222222222', name: 'Ali', branch_name: 'Main' };
const absent = { id: '33333333-3333-4333-8333-333333333333', name: 'Manu', branch_name: 'Main' };

beforeEach(() => {
  vi.clearAllMocks();
  api.vehicleWorkDay.mockResolvedValue({ vehicle_id: vehicle.id, work_date: '2026-12-18', version: 0, workers: [] });
  api.vehicleWorkSummary.mockResolvedValue({ vehicle_id: vehicle.id, worker_count: 0, work_days: 0, worker_days: 0 });
  api.dailyAttendance.mockResolvedValue({ results: [
    { person: present, attendance: { status: 'PRESENT' } },
    { person: absent, attendance: { status: 'ABSENT' } },
  ] });
  api.vehicleWorkHistory.mockResolvedValue({ results: [], previous: null, next: null, count: 0 });
  api.saveVehicleWorkDay.mockResolvedValue({ vehicle_id: vehicle.id, work_date: '2026-12-18', version: 1, person_ids: [present.id] });
});

describe('VehicleWorkModal', () => {
  it('keeps the selected day open while a worker save is pending', async () => {
    let finish: (value: unknown) => void = () => {};
    api.saveVehicleWorkDay.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const user = userEvent.setup();
    const onClose = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><VehicleWorkModal companyId="company" userId="user" initialVehicle={vehicle} canWrite onClose={onClose} /></QueryClientProvider>);
    await user.click(await screen.findByRole('checkbox', { name: /Ali/ }));
    await user.click(screen.getByRole('button', { name: 'Save workers' }));
    expect(screen.getByRole('button', { name: 'Close vehicle workers' })).toBeDisabled();
    expect(screen.getByLabelText('Date')).toBeDisabled();
    await user.keyboard('{Escape}');
    expect(onClose).not.toHaveBeenCalled();
    finish({ vehicle_id: vehicle.id, work_date: '2026-12-18', version: 1, person_ids: [present.id] });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Close vehicle workers' })).toBeEnabled());
  });
  it('shows only attending workers and saves the selected worker with the loaded version', async () => {
    const user = userEvent.setup();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><VehicleWorkModal companyId="company" userId="user" initialVehicle={vehicle} canWrite onClose={vi.fn()} /></QueryClientProvider>);
    const dialog = screen.getByRole('dialog', { name: 'Vehicle workers' });
    expect(await within(dialog).findByText('Ali')).toBeInTheDocument();
    expect(within(dialog).queryByText('Manu')).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole('checkbox', { name: /Ali/ }));
    await user.click(within(dialog).getByRole('button', { name: 'Save workers' }));
    await waitFor(() => expect(api.saveVehicleWorkDay).toHaveBeenCalledWith('company', 'user', vehicle.id, {
      work_date: '2026-12-18', person_ids: [present.id], expected_version: 0,
    }));
  });

  it('allows a read-only user to inspect the work without a save button', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><VehicleWorkModal companyId="company" userId="user" initialVehicle={vehicle} canWrite={false} onClose={vi.fn()} /></QueryClientProvider>);
    expect(await screen.findByText('Ali')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Ali/ })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save workers' })).not.toBeInTheDocument();
  });
});
