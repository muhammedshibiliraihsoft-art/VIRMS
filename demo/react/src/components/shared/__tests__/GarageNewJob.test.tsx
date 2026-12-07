import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { GarageNewJob } from '../GarageNewJob';
import { garageApi } from '../../../api/garageApi';
import { phase5Api } from '../../../api/phase5Api';

vi.mock('../../../api/garageApi', () => ({ garageApi: { createJob: vi.fn() } }));
vi.mock('../../../api/phase5Api', () => ({ phase5Api: { vehicleRegister: vi.fn() } }));

const ids = { vehicle: '11111111-1111-4111-8111-111111111111', branch: '22222222-2222-4222-8222-222222222222' };
const customerRow = {
  id: ids.vehicle, company_id: 'company', branch_id: ids.branch, branch_name: 'Central',
  registration: 'KL01AB1234', model: 'Car', is_active: true, is_sold: false, sale_id: null,
  contexts: ['EXTERNAL_CUSTOMER'], type: 'Customer', person: 'Ravi', person_label: 'Customer',
  status: 'COMPLETED', purchase_cost: null, total_cost: '3500.00', financial_available: true,
  customer_job_count: 1, customer_contact: 'Ravi', customer_phone: '9847012345', customer_status: 'COMPLETED',
  customer_cost_total: '3500.00', customer_charge_total: '5000.00', customer_received_total: '3000.00',
  customer_outstanding_total: '2000.00',
};
const stockRow = {
  ...customerRow, contexts: ['STOCK'], type: 'Stock / Investor', person: 'North Motors', person_label: 'Seller',
  status: 'PURCHASED', purchase_cost: '9000.00', total_cost: '9500.00',
  customer_job_count: 0, customer_contact: null, customer_phone: null, customer_status: null,
  customer_cost_total: null, customer_charge_total: null, customer_received_total: null, customer_outstanding_total: null,
};
const created = vi.fn();
const page = (results: unknown[]) => ({ count: results.length, previous: null, next: null, results });

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(phase5Api.vehicleRegister).mockResolvedValue(page([customerRow]) as never);
});
const renderForm = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}><GarageNewJob companyId="company" userId="user" onCreated={created} onClose={() => {}} /></QueryClientProvider>);
const selectVehicle = async (id: string) => fireEvent.change(await screen.findByLabelText('Vehicle'), { target: { value: id } });

describe('Garage job creation', () => {
  it('reuses the registered customer contact for a customer Vehicle', async () => {
    vi.mocked(garageApi.createJob).mockResolvedValue({ id: 'new-job' } as never);
    renderForm();
    await selectVehicle(ids.vehicle);
    expect(screen.getByLabelText('Job type')).toHaveValue('EXTERNAL_CUSTOMER');
    expect(screen.getByLabelText('Customer name')).toHaveValue('Ravi');
    expect(screen.getByLabelText('Customer name')).toHaveAttribute('readonly');
    expect(screen.getByLabelText('Phone (optional)')).toHaveValue('9847012345');
    fireEvent.click(screen.getByRole('button', { name: 'Change' }));
    expect(screen.getByLabelText('Customer name')).not.toHaveAttribute('readonly');
    fireEvent.click(screen.getByRole('button', { name: 'Save job' }));
    await vi.waitFor(() => expect(created).toHaveBeenCalledWith({ id: 'new-job' }));
    expect(garageApi.createJob).toHaveBeenCalledWith('company', 'user', { vehicle_id: ids.vehicle, branch_id: ids.branch, context: 'EXTERNAL_CUSTOMER', contact_name: 'Ravi', contact_phone: '9847012345' });
  });

  it('blocks a second open customer Job for the same Vehicle', async () => {
    vi.mocked(phase5Api.vehicleRegister).mockResolvedValue(page([{ ...customerRow, customer_status: 'IN_SERVICE' }]) as never);
    renderForm();
    await selectVehicle(ids.vehicle);
    expect(await screen.findByRole('alert')).toHaveTextContent('already has an open customer Job');
    expect(screen.getByRole('button', { name: 'Save job' })).toBeDisabled();
    expect(garageApi.createJob).not.toHaveBeenCalled();
  });

  it('keeps a Stock Vehicle on the Stock Job type and still saves the required customer name', async () => {
    vi.mocked(phase5Api.vehicleRegister).mockResolvedValue(page([stockRow]) as never);
    vi.mocked(garageApi.createJob).mockResolvedValue({ id: 'stock-job' } as never);
    renderForm();
    await selectVehicle(ids.vehicle);
    expect(screen.getByLabelText('Job type')).toHaveValue('STOCK');
    fireEvent.change(screen.getByLabelText('Job type'), { target: { value: 'EXTERNAL_CUSTOMER' } });
    fireEvent.change(screen.getByLabelText('Customer name'), { target: { value: ' Alex ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save job' }));
    await vi.waitFor(() => expect(garageApi.createJob).toHaveBeenCalledWith('company', 'user', { vehicle_id: ids.vehicle, branch_id: ids.branch, context: 'EXTERNAL_CUSTOMER', contact_name: 'Alex', contact_phone: '' }));
  });

  it('leaves the form and selection available when saving fails', async () => {
    vi.mocked(phase5Api.vehicleRegister).mockResolvedValue(page([stockRow]) as never);
    vi.mocked(garageApi.createJob).mockRejectedValue(new Error('Save failed'));
    renderForm();
    await selectVehicle(ids.vehicle);
    fireEvent.click(screen.getByRole('button', { name: 'Save job' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Save failed');
    expect(created).not.toHaveBeenCalled();
    expect(screen.getByText(/Selected:/)).toHaveTextContent('KL01AB1234');
  });

  it('defaults bare customer-only and sold stock vehicles to EXTERNAL_CUSTOMER with STOCK disabled', async () => {
    const bareRow = {
      ...stockRow,
      id: '33333333-3333-4333-8333-333333333333',
      registration: 'KL01NEW001',
      contexts: [],
      status: 'REGISTERED',
      purchase_cost: null,
      type: 'Vehicle',
      person_label: 'Source',
      person: '—',
    };
    const soldStockRow = {
      ...stockRow,
      id: '44444444-4444-4444-8444-444444444444',
      registration: 'KL01SOLD01',
      is_sold: true,
      status: 'SOLD',
    };
    vi.mocked(phase5Api.vehicleRegister).mockResolvedValue(page([bareRow, soldStockRow]) as never);
    renderForm();

    await selectVehicle(bareRow.id);
    expect(screen.getByLabelText('Job type')).toHaveValue('EXTERNAL_CUSTOMER');
    expect(screen.getByRole('option', { name: 'Stock vehicle' })).toBeDisabled();

    await selectVehicle(soldStockRow.id);
    expect(screen.getByLabelText('Job type')).toHaveValue('EXTERNAL_CUSTOMER');
    expect(screen.getByRole('option', { name: 'Stock vehicle' })).toBeDisabled();
  });
});
