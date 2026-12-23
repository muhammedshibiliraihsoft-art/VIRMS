import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AllVehiclesView } from '../AllVehiclesView';
import { phase5Api } from '../../api/phase5Api';
import { garageApi } from '../../api/garageApi';

const mocks = vi.hoisted(() => ({
  useAuth: vi.fn(),
  useCompanyModuleStates: vi.fn(),
  canWrite: vi.fn(),
  vehicleRegister: vi.fn(),
  createVehicle: vi.fn(),
  investors: vi.fn(),
  createJob: vi.fn(),
  jobs: vi.fn(),
  customerCosts: vi.fn(),
  receipts: vi.fn(),
  customerCostsBatch: vi.fn(),
  printJob: vi.fn(),
  useInventoryProducts: vi.fn(),
}));

vi.mock('../../auth/AuthContext', () => ({ useAuth: mocks.useAuth }));
vi.mock('../../api/queries', () => ({
  hasCompanyBranchReadRole: () => true,
  useCompanyModuleStates: mocks.useCompanyModuleStates,
}));
vi.mock('../../api/phase5Api', () => ({
  phase5Api: {
    vehicleRegister: mocks.vehicleRegister,
    createVehicle: mocks.createVehicle,
    investors: mocks.investors,
  },
}));
vi.mock('../../api/garageApi', () => ({
  garageApi: {
    createJob: mocks.createJob,
    jobs: mocks.jobs,
    customerCosts: mocks.customerCosts,
    receipts: mocks.receipts,
    customerCostsBatch: mocks.customerCostsBatch,
    printJob: mocks.printJob,
  },
}));
vi.mock('../../api/accountingApi', () => ({
  accountingCategories: vi.fn().mockResolvedValue([]),
  accountingAccounts: vi.fn().mockResolvedValue([]),
}));
vi.mock('../../api/inventoryQueries', () => ({
  useInventoryProducts: mocks.useInventoryProducts,
  useSuppliers: () => ({ data: { results: [], count: 0 }, isPending: false, isError: false }),
  useCreateSupplier: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));
vi.mock('../../auth/RolePresentationContext', () => ({ useCanPresentBusinessWriteActions: mocks.canWrite }));

const ids = {
  user: '11111111-1111-4111-8111-111111111111',
  company: '22222222-2222-4222-8222-222222222222',
  branch: '33333333-3333-4333-8333-333333333333',
  vehicle: '44444444-4444-4444-8444-444444444444',
};

const vehicle = {
  id: ids.vehicle,
  company_id: ids.company,
  branch_id: ids.branch,
  branch_name: 'West Branch',
  registration: 'KL 11 API 9001',
  model: 'Jeep Wrangler',
  is_active: true,
  is_sold: false,
  sale_id: null,
  contexts: ['STOCK'],
  type: 'Stock / Investor',
  person: 'North Motors',
  person_label: 'Seller',
  status: 'PURCHASED',
  purchase_cost: '9000.00',
  total_cost: '9500.00',
  financial_available: true,
  customer_job_count: 0,
  customer_contact: null,
  customer_status: null,
} as const;

const summary = {
  total: 1,
  stock_count: 1,
  customer_count: 0,
  stock_total_cost: '9500.00',
  in_work: 0,
  sold: 0,
  purchased: 1,
  customer_jobs: 0,
  open_customer_jobs: 0,
  completed_customer_jobs: 0,
  stock_in_work: 0,
  stock_purchased: 1,
  stock_sold: 0,
};

function response(page = 1, count = 1, stockOverrides: Partial<typeof summary> = {}) {
  return {
    company_id: ids.company,
    branch_id: null,
    count,
    next: page === 1 && count > 20 ? 'page=2' : null,
    previous: page > 1 ? 'page=1' : null,
    results: count === 0 ? [] : page === 1 ? [vehicle] : [{ ...vehicle, id: '55555555-5555-4555-8555-555555555555', registration: 'KL 11 API 9002' }],
    summary: { ...summary, total: count, stock_count: count, ...stockOverrides },
  };
}

function renderView(mode: 'all' | 'customer' = 'all') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AllVehiclesView
        mode={mode}
        onRegisterVehicle={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.canWrite.mockReturnValue(false);
  mocks.investors.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.useInventoryProducts.mockReturnValue({ data: { results: [] }, isPending: false, isError: false });
  mocks.useAuth.mockReturnValue({
    status: 'authenticated',
    user: { id: ids.user, companies: [{ id: ids.company, roles: ['accountant'] }] },
    currentCompany: {
      id: ids.company,
      branches: [{ id: ids.branch, tenant_id: ids.company, name: 'West Branch' }],
      company_wide_roles: ['accountant'],
      roles: ['accountant'],
    },
  });
  mocks.useCompanyModuleStates.mockReturnValue({
    isLoading: false,
    isSuccess: true,
    isError: false,
    data: { modules: [{ code: 'vehicle_management', state: 'enabled' }] },
  });
  vi.mocked(phase5Api.vehicleRegister).mockResolvedValue(response() as never);
});

describe('AllVehiclesView live Vehicle register', () => {
  it('renders authorized API values and keeps money strings exact instead of showing prototype rows', async () => {
    renderView();

    expect(await screen.findByText('KL 11 API 9001')).toBeInTheDocument();
    expect(screen.getByText('West Branch')).toBeInTheDocument();
    expect(screen.getAllByText('₹9,500.00').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('region', { name: 'Page key metrics' })).toHaveTextContent('Total Vehicles');
    expect(screen.getByRole('region', { name: 'Page key metrics' })).toHaveTextContent('1');
    expect(screen.queryByText('KL 11 AB 4821')).not.toBeInTheDocument();
    expect(phase5Api.vehicleRegister).toHaveBeenCalledWith(ids.company, {
      page: 1, search: undefined, context: 'stock', status: 'all',
    }, expect.any(AbortSignal));
  });

  it('uses server pagination controls and requests the next page', async () => {
    vi.mocked(phase5Api.vehicleRegister)
      .mockResolvedValueOnce(response(1, 21) as never)
      .mockResolvedValueOnce(response(2, 21) as never);
    renderView();

    fireEvent.click(await screen.findByRole('button', { name: 'Next' }));

    expect(await screen.findByText('KL 11 API 9002')).toBeInTheDocument();
    await waitFor(() => expect(phase5Api.vehicleRegister).toHaveBeenLastCalledWith(ids.company, {
      page: 2, search: undefined, context: 'stock', status: 'all',
    }, expect.any(AbortSignal)));
  });

  it('sends category changes to the API and uses customer-job KPIs on the Customer view', async () => {
    vi.mocked(phase5Api.vehicleRegister).mockResolvedValueOnce({
      ...response(),
      results: [],
      summary: { ...summary, total: 1, customer_count: 1, customer_jobs: 2, open_customer_jobs: 1, completed_customer_jobs: 1 },
    } as never);
    renderView('customer');

    const metrics = screen.getByRole('region', { name: 'Page key metrics' });
    expect(await screen.findByText('No vehicles found')).toBeInTheDocument();
    expect(metrics).toHaveTextContent('Customer Vehicles');
    expect(metrics).toHaveTextContent('Open Customer Jobs');
    expect(metrics).toHaveTextContent('Completed Customer Jobs');
    await waitFor(() => expect(phase5Api.vehicleRegister).toHaveBeenCalledWith(ids.company, {
      page: 1, search: undefined, context: 'customer', status: 'all',
    }, expect.any(AbortSignal)));
  });

  it('shows zero only for a successful empty API response', async () => {
    vi.mocked(phase5Api.vehicleRegister).mockResolvedValueOnce(response(1, 0) as never);
    renderView();

    expect(await screen.findByText('No vehicles found')).toBeInTheDocument();
    const metrics = screen.getByRole('region', { name: 'Page key metrics' });
    expect(metrics).toHaveTextContent('0');
    expect(metrics).not.toHaveTextContent('Unavailable');
  });

  it('does not turn an API failure into zero-valued live KPIs', async () => {
    vi.mocked(phase5Api.vehicleRegister).mockRejectedValueOnce(new Error('Forbidden'));
    renderView();

    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded');
    expect(screen.getByRole('region', { name: 'Page key metrics' })).toHaveTextContent('Unavailable');
    expect(screen.getByRole('region', { name: 'Page key metrics' })).not.toHaveTextContent('₹0.00');
  });

  it('opens the customer vehicle registration modal in-place without redirecting', async () => {
    mocks.canWrite.mockReturnValue(true);
    mocks.useCompanyModuleStates.mockReturnValue({
      isLoading: false,
      isSuccess: true,
      isError: false,
      data: {
        modules: [
          { code: 'vehicle_management', state: 'enabled' },
          { code: 'garage', state: 'enabled' },
        ],
      },
    });
    const onRegisterVehicle = vi.fn();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(
      <QueryClientProvider client={queryClient}>
        <AllVehiclesView mode="customer" onRegisterVehicle={onRegisterVehicle} />
      </QueryClientProvider>,
    );

    const registerBtn = await screen.findByRole('button', { name: /Register Vehicle/i });
    fireEvent.click(registerBtn);

    expect(onRegisterVehicle).not.toHaveBeenCalled();
    expect(await screen.findByRole('dialog', { name: 'Register customer vehicle' })).toBeInTheDocument();

    const regInput = screen.getByLabelText('Registration *') as HTMLInputElement;
    fireEvent.change(regInput, { target: { value: 'kl10ab1234' } });
    expect(regInput.value).toBe('KL10AB1234');
  });

  it('invalidates vehicle queries and switches to Retry creating job when Customer Step 2 fails', async () => {
    mocks.canWrite.mockReturnValue(true);
    mocks.useCompanyModuleStates.mockReturnValue({
      isLoading: false,
      isSuccess: true,
      isError: false,
      data: {
        modules: [
          { code: 'vehicle_management', state: 'enabled' },
          { code: 'garage', state: 'enabled' },
        ],
      },
    });
    mocks.createVehicle.mockResolvedValueOnce({
      id: ids.vehicle,
      company_id: ids.company,
      branch_id: ids.branch,
      branch_name: 'West Branch',
      registration: 'KL10ZZ9999',
      model: 'Swift',
      is_active: true,
      is_sold: false,
      sale_id: null,
    });
    mocks.createJob.mockRejectedValueOnce(new Error('Garage service down'));
    renderView('customer');

    fireEvent.click(await screen.findByRole('button', { name: /Register Vehicle/i }));
    fireEvent.change(await screen.findByLabelText('Registration *'), { target: { value: 'KL10ZZ9999' } });
    fireEvent.change(screen.getByLabelText('Model / description *'), { target: { value: 'Swift' } });
    fireEvent.change(screen.getByLabelText('Customer name (optional)'), { target: { value: 'Nikhil' } });
    fireEvent.change(screen.getByLabelText('Customer phone (optional)'), { target: { value: '9847000001' } });
    const initialCalls = vi.mocked(phase5Api.vehicleRegister).mock.calls.length;

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/Garage service down/);
    expect(screen.getByRole('button', { name: 'Retry creating job' })).toBeInTheDocument();
    await waitFor(() => expect(vi.mocked(phase5Api.vehicleRegister).mock.calls.length).toBeGreaterThan(initialCalls));
    expect(vi.mocked(garageApi.createJob)).toHaveBeenCalledTimes(1);
  });

  it('clears investorFilterId when Reset filters is clicked', async () => {
    const investorId = '77777777-7777-4777-8777-777777777777';
    mocks.useCompanyModuleStates.mockReturnValue({
      isLoading: false,
      isSuccess: true,
      isError: false,
      data: {
        modules: [
          { code: 'vehicle_management', state: 'enabled' },
          { code: 'investment', state: 'enabled' },
        ],
      },
    });
    mocks.investors.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{ id: investorId, company_id: ids.company, name: 'Arun', is_active: true }],
    });
    vi.mocked(phase5Api.vehicleRegister)
      .mockResolvedValueOnce(response(1, 1) as never)
      .mockResolvedValueOnce({ ...response(1, 0), results: [] } as never)
      .mockResolvedValueOnce(response(1, 1) as never);

    renderView('all');

    const investorSelect = await screen.findByLabelText('Filter by Investor');
    fireEvent.change(investorSelect, { target: { value: investorId } });

    expect(await screen.findByText('No vehicles found')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Reset filters' }));

    expect(await screen.findByText('KL 11 API 9001')).toBeInTheDocument();
    expect((screen.getByLabelText('Filter by Investor') as HTMLSelectElement).value).toBe('');
    expect(vi.mocked(phase5Api.vehicleRegister)).toHaveBeenLastCalledWith(
      ids.company,
      { page: 1, search: undefined, context: 'stock', status: 'all' },
      expect.any(AbortSignal),
    );
  });

  it('filters All Vehicles by All / Unsold / Sold without mixing Customer Vehicles', async () => {
    vi.mocked(phase5Api.vehicleRegister).mockResolvedValue(
      response(1, 3, { total: 5, stock_count: 3, customer_count: 2, stock_sold: 1, sold: 1 }) as never,
    );

    renderView('all');

    expect(await screen.findByText('KL 11 API 9001')).toBeInTheDocument();
    const metrics = screen.getByRole('region', { name: 'Page key metrics' });
    expect(metrics).toHaveTextContent('Total Vehicles3');
    expect(metrics).toHaveTextContent('Unsold Vehicles2');
    expect(metrics).toHaveTextContent('Sold Vehicles1');

    const group = screen.getByRole('group', { name: 'Filter by sale status' });
    expect(group.querySelectorAll('button')).toHaveLength(4);
    expect(screen.queryByText('Customer Service')).not.toBeInTheDocument();

    fireEvent.click(group.querySelectorAll('button')[1]);
    await waitFor(() => expect(vi.mocked(phase5Api.vehicleRegister)).toHaveBeenLastCalledWith(
      ids.company,
      { page: 1, search: undefined, context: 'stock', status: 'unsold' },
      expect.any(AbortSignal),
    ));

    fireEvent.click(group.querySelectorAll('button')[2]);
    await waitFor(() => expect(vi.mocked(phase5Api.vehicleRegister)).toHaveBeenLastCalledWith(
      ids.company,
      { page: 1, search: undefined, context: 'stock', status: 'advanced' },
      expect.any(AbortSignal),
    ));

    fireEvent.click(group.querySelectorAll('button')[3]);
    await waitFor(() => expect(vi.mocked(phase5Api.vehicleRegister)).toHaveBeenLastCalledWith(
      ids.company,
      { page: 1, search: undefined, context: 'stock', status: 'sold' },
      expect.any(AbortSignal),
    ));
  });

  it('opens CustomerVehicleWorkspaceModal, auto-fills default_fitting_charge on product selection, and dual-prints Customer vs Office Copy', async () => {
    const jobId = '88888888-8888-4888-8888-888888888888';
    const prodId = '77777777-7777-4777-8777-777777777777';
    mocks.canWrite.mockReturnValue(true);
    mocks.useCompanyModuleStates.mockReturnValue({
      isLoading: false,
      isSuccess: true,
      isError: false,
      data: {
        modules: [
          { code: 'vehicle_management', state: 'enabled' },
          { code: 'garage', state: 'enabled' },
          { code: 'accounting', state: 'enabled' },
        ],
      },
    });
    mocks.useInventoryProducts.mockReturnValue({
      isPending: false,
      isError: false,
      data: {
        results: [
          {
            id: prodId,
            company_id: ids.company,
            branch_id: ids.branch,
            branch_name: 'West Branch',
            name: 'Brake Pad',
            sku: 'BP-1',
            unit: 'pcs',
            purchase_price: '1200.00',
            retail_price: '1800.00',
            default_fitting_charge: '450.00',
            stock_qty: '5.00',
            is_active: true,
          },
        ],
      },
    });
    vi.mocked(phase5Api.vehicleRegister).mockResolvedValue({
      ...response(1, 1),
      results: [
        {
          ...vehicle,
          id: '99999999-9999-4999-8999-999999999999',
          registration: 'KL07CUST99',
          model: 'Honda City',
          contexts: ['EXTERNAL_CUSTOMER'],
          type: 'Customer Service',
          person: 'Ravi',
          person_label: 'Customer',
          customer_status: 'OPEN',
          customer_contact: 'Ravi',
          customer_phone: '9876543210',
          customer_job_count: 1,
          customer_charge_total: '5000.00',
          customer_received_total: '2000.00',
          customer_outstanding_total: '3000.00',
        },
      ],
    } as never);
    mocks.jobs.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [
        {
          id: jobId,
          company_id: ids.company,
          branch_id: ids.branch,
          branch_name: 'West Branch',
          vehicle_id: '99999999-9999-4999-8999-999999999999',
          vehicle_registration: 'KL07CUST99',
          vehicle_model: 'Honda City',
          context: 'EXTERNAL_CUSTOMER',
          status: 'OPEN',
          status_version: 0,
          contact_name: 'Ravi',
          contact_phone: '9876543210',
          customer_charge: '5000.00',
          charge_version: 1,
          received: '2000.00',
          outstanding: '3000.00',
          created_at: '2026-12-08T10:00:00Z',
        },
      ],
    });
    mocks.customerCosts.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
    mocks.receipts.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
    mocks.customerCostsBatch.mockResolvedValue({ count: 1, results: [] });
    mocks.printJob.mockResolvedValue({
      id: jobId,
      vehicle_id: '99999999-9999-4999-8999-999999999999',
      branch_id: ids.branch,
      vehicle_registration: 'KL07CUST99',
      vehicle_model: 'Honda City',
      branch_name: 'West Branch',
      context: 'EXTERNAL_CUSTOMER',
      contact_name: 'Ravi',
      contact_phone: '9876543210',
      status: 'OPEN',
      status_version: 0,
      created_at: '2026-12-08T10:00:00Z',
      company_name: 'VIRMS Garage',
      customer_charge: '5000.00',
      charge_version: 1,
      received: '2000.00',
      outstanding: '3000.00',
      customer_cost_total: '1650.00',
      charges: [{ id: 'chg-1', version: 1, amount: '5000.00', reason: 'Service', reference: 'BILL-1', actor_id: ids.user, created_at: '2026-12-08T10:00:00Z' }],
      costs: [
        {
          id: 'cost-1',
          version: 0,
          description: 'Brake Pad',
          amount: '1650.00',
          paid: '0.00',
          refunded: '0.00',
          payable: '1650.00',
          reference: 'GC-1',
          actor_id: ids.user,
          created_at: '2026-12-08T10:05:00Z',
          inventory_product_id: prodId,
          inventory_product_name: 'Brake Pad',
          inventory_quantity: '1.00',
          inventory_price_type: 'PURCHASE',
          inventory_unit_price: '1200.00',
          inventory_purchase_unit_price: '1200.00',
          inventory_retail_unit_price: '1800.00',
          fitting_charge: '450.00',
        },
      ],
      receipts: [],
    });

    renderView('customer');

    fireEvent.click(await screen.findByText('KL07CUST99'));
    expect(await screen.findByRole('dialog', { name: /Customer vehicle workspace/i })).toBeInTheDocument();

    fireEvent.click(await screen.findByRole('button', { name: /Add expense/i }));
    expect(screen.queryByLabelText(/Investor/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Inventory Part' }));
    fireEvent.focus(screen.getByRole('combobox', { name: 'Inventory product' }));
    fireEvent.click(await screen.findByRole('option', { name: /Brake Pad/i }));

    const fittingInput = document.getElementById('customer-vehicle-inv-0-fitting') as HTMLInputElement;
    expect(fittingInput.value).toBe('450.00');

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(mocks.customerCostsBatch).toHaveBeenCalledWith(ids.company, ids.user, jobId, [
        expect.objectContaining({
          inventory_product_id: prodId,
          fitting_charge: '450.00',
        }),
      ]);
    });

    fireEvent.click(screen.getByRole('button', { name: /Print \/ Save PDF/i }));
    const copySelect = await screen.findByLabelText('Print copy') as HTMLSelectElement;
    expect(copySelect.value).toBe('customer');
    const customerPreview = (await screen.findByTitle('Print preview') as HTMLIFrameElement).getAttribute('srcdoc') ?? '';
    expect(customerPreview).toContain('₹1,800.00');
    expect(customerPreview).not.toContain('₹1,200.00');
    expect(customerPreview).not.toContain('INTERNAL DOCUMENT');

    fireEvent.change(copySelect, { target: { value: 'office' } });
    const officePreview = (screen.getByTitle('Print preview') as HTMLIFrameElement).getAttribute('srcdoc') ?? '';
    expect(officePreview).toContain('INTERNAL DOCUMENT');
    expect(officePreview).toContain('₹1,200.00');
    expect(officePreview).toContain('₹1,800.00');
  });

  it('renders uniform first-frame Acquisition & Expenses across Sold, Advanced, and In Stock cards without extra card-face rows', async () => {
    vi.mocked(phase5Api.vehicleRegister).mockResolvedValue({
      company_id: ids.company,
      branch_id: null,
      count: 3,
      next: null,
      previous: null,
      summary: {
        total: 3, stock_count: 3, customer_count: 0, stock_total_cost: '400000.00',
        in_work: 0, advanced: 1, sold: 1, purchased: 1,
        customer_jobs: 0, open_customer_jobs: 0, completed_customer_jobs: 0,
        stock_in_work: 0, stock_purchased: 1, stock_advanced: 1, stock_sold: 1,
      },
      results: [
        {
          id: '11111111-1111-4111-8111-111111111101',
          company_id: ids.company,
          branch_id: ids.branch,
          branch_name: 'Central',
          registration: 'KL 11 SOLD 1',
          model: 'Swift',
          is_active: true,
          is_sold: true,
          sale_id: '22222222-2222-4222-8222-222222222201',
          sale_payment_status: 'PAID',
          sale_receivable: '0.00',
          contexts: ['STOCK'],
          type: 'Stock / Investor',
          person: 'Ayaan',
          person_label: 'Investor',
          status: 'SOLD',
          purchase_cost: '100000.00',
          total_cost: '110000.00',
          acquisition_cost: '100000.00',
          expenses_total: '10000.00',
          gross_profit: '50000.00',
          net_profit: '40000.00',
          collected_amount: '150000.00',
          pending_receivable: '0.00',
          is_handed_over: true,
          days_to_handover: 12,
          financial_available: true,
          customer_job_count: 0,
          customer_contact: null,
          customer_phone: null,
          customer_status: null,
          customer_cost_total: null,
          customer_charge_total: null,
          customer_received_total: null,
          customer_outstanding_total: null,
        },
        {
          id: '11111111-1111-4111-8111-111111111102',
          company_id: ids.company,
          branch_id: ids.branch,
          branch_name: 'Central',
          registration: 'KL 11 ADV 2',
          model: 'Polo',
          is_active: true,
          is_sold: true,
          sale_id: '22222222-2222-4222-8222-222222222202',
          sale_payment_status: 'PARTIAL',
          sale_receivable: '80000.00',
          contexts: ['STOCK'],
          type: 'Stock / Investor',
          person: 'Ayaan',
          person_label: 'Investor',
          status: 'ADVANCED',
          purchase_cost: '90000.00',
          total_cost: '95000.00',
          acquisition_cost: '90000.00',
          expenses_total: '5000.00',
          collected_amount: '40000.00',
          pending_receivable: '80000.00',
          is_handed_over: false,
          financial_available: true,
          customer_job_count: 0,
          customer_contact: null,
          customer_phone: null,
          customer_status: null,
          customer_cost_total: null,
          customer_charge_total: null,
          customer_received_total: null,
          customer_outstanding_total: null,
        },
        {
          id: '11111111-1111-4111-8111-111111111103',
          company_id: ids.company,
          branch_id: ids.branch,
          branch_name: 'Central',
          registration: 'KL 11 STK 3',
          model: 'i20',
          is_active: true,
          is_sold: false,
          sale_id: null,
          contexts: ['STOCK'],
          type: 'Stock / Investor',
          person: 'Ayaan',
          person_label: 'Investor',
          status: 'PURCHASED',
          purchase_cost: '190000.00',
          total_cost: '195000.00',
          acquisition_cost: '190000.00',
          expenses_total: '5000.00',
          financial_available: true,
          customer_job_count: 0,
          customer_contact: null,
          customer_phone: null,
          customer_status: null,
          customer_cost_total: null,
          customer_charge_total: null,
          customer_received_total: null,
          customer_outstanding_total: null,
        },
      ],
    } as never);

    renderView('all');
    expect(await screen.findByText('KL 11 SOLD 1')).toBeInTheDocument();
    expect(screen.getByText('₹1,00,000.00')).toBeInTheDocument();
    expect(screen.getByText('₹10,000.00')).toBeInTheDocument();
    expect(screen.getByText('KL 11 ADV 2')).toBeInTheDocument();
    expect(screen.getByText('Not Handed Over')).toBeInTheDocument();
    expect(screen.getByText('KL 11 STK 3')).toBeInTheDocument();
    expect(screen.getByText('₹1,90,000.00')).toBeInTheDocument();
    expect(screen.queryByText('Gross Profit')).not.toBeInTheDocument();
    expect(screen.queryByText('12d')).not.toBeInTheDocument();
    expect(screen.queryByText(/Due ₹80,000\.00/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Stock Days/i)).not.toBeInTheDocument();
  });
});
