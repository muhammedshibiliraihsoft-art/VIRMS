import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { initialData } from '../../data/mockData';
import { SettingsAdminView } from '../shared/SettingsAdminView';

const mockUseAuth = vi.fn();
vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => mockUseAuth(),
}));

const mockBranches = vi.fn();
const mockCreateBranch = vi.fn();
const mockChangePassword = vi.fn();
const mockListCompanyAccounts = vi.fn();
const mockProvisionAccount = vi.fn();
const mockResetAccountPassword = vi.fn();
const mockSetAccountStatus = vi.fn();
const mockRevokeAccountSessions = vi.fn();
const mockListPasswordResetRequests = vi.fn();
const mockDismissPasswordResetRequest = vi.fn();

vi.mock('../../api/authApi', () => ({
  authApi: {
    branches: (...args: unknown[]) => mockBranches(...args),
    createBranch: (...args: unknown[]) => mockCreateBranch(...args),
    phase5Branches: (...args: unknown[]) => mockBranches(...args),
    changePassword: (...args: unknown[]) => mockChangePassword(...args),
    listCompanyAccounts: (...args: unknown[]) => mockListCompanyAccounts(...args),
    provisionAccount: (...args: unknown[]) => mockProvisionAccount(...args),
    resetAccountPassword: (...args: unknown[]) => mockResetAccountPassword(...args),
    setAccountStatus: (...args: unknown[]) => mockSetAccountStatus(...args),
    revokeAccountSessions: (...args: unknown[]) => mockRevokeAccountSessions(...args),
    listPasswordResetRequests: (...args: unknown[]) => mockListPasswordResetRequests(...args),
    dismissPasswordResetRequest: (...args: unknown[]) => mockDismissPasswordResetRequest(...args),
  },
}));

describe('tenant Settings role presentation', () => {
  it('exposes appearance only, keeping Branch administration and demo-data controls out', () => {
    render(
      <SettingsAdminView
        initialTab="theme-appearance"
        data={initialData}
        currentThemePalette="default"
        onSelectThemePalette={vi.fn()}
        onUpdateData={vi.fn()}
        onOpenFormModal={vi.fn()}
        onSuccessMessage={vi.fn()}
        showNonThemeTabs={false}
      />
    );

    expect(screen.getByRole('heading', { name: 'Appearance & Theme' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Appearance & Theme' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Garages / Branches' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Demo Data & Seed' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Export Snapshot (JSON)' })).not.toBeInTheDocument();
  });

  it('loads backend branches and creates a branch from the Add Branch modal for company-wide owner', async () => {
    mockUseAuth.mockReturnValue({
      user: { roles: ['owner'] },
      currentCompany: {
        id: 'comp-1',
        name: 'Test Motors',
        company_wide_roles: ['owner'],
      },
    });
    mockBranches.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{ id: 'br-1', tenant_id: 'comp-1', name: 'testbr1' }],
    });
    mockCreateBranch.mockResolvedValue({
      id: 'br-2',
      tenant_id: 'comp-1',
      name: 'Kochi North',
    });

    const onSuccessMessage = vi.fn();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <SettingsAdminView
          initialTab="garages-branches"
          data={initialData}
          currentThemePalette="default"
          onSelectThemePalette={vi.fn()}
          onUpdateData={vi.fn()}
          onOpenFormModal={vi.fn()}
          onSuccessMessage={onSuccessMessage}
          showNonThemeTabs={true}
        />
      </QueryClientProvider>
    );

    expect(await screen.findByText('testbr1')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Add Branch' }));
    const input = await screen.findByLabelText('Branch Name *');
    fireEvent.change(input, { target: { value: 'Kochi North' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create Branch' }));

    await waitFor(() => {
      expect(mockCreateBranch).toHaveBeenCalledWith('comp-1', 'Kochi North');
      expect(onSuccessMessage).toHaveBeenCalledWith('Branch "Kochi North" created.');
    });
  });

  it('shows Change My Password to authenticated users while hiding User Accounts & Access from Owner', async () => {
    mockUseAuth.mockReturnValue({
      user: { id: 'owner-1', roles: ['owner'] },
      currentCompany: {
        id: 'comp-1',
        name: 'Test Motors',
        company_wide_roles: ['owner'],
      },
    });
    mockChangePassword.mockResolvedValue({ detail: 'Password changed' });

    const onSuccessMessage = vi.fn();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <SettingsAdminView
          initialTab="theme-appearance"
          data={initialData}
          currentThemePalette="default"
          onSelectThemePalette={vi.fn()}
          onUpdateData={vi.fn()}
          onOpenFormModal={vi.fn()}
          onSuccessMessage={onSuccessMessage}
          showNonThemeTabs={false}
          showBranchesTab={true}
        />
      </QueryClientProvider>
    );

    expect(screen.queryByRole('button', { name: 'User Accounts & Access' })).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Change My Password' })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Current Password'), { target: { value: 'old-secret-123' } });
    fireEvent.change(screen.getByLabelText('New Password'), { target: { value: 'new-secret-456' } });
    fireEvent.change(screen.getByLabelText('Confirm New Password'), { target: { value: 'new-secret-456' } });
    fireEvent.click(screen.getByRole('button', { name: 'Update Password' }));

    await waitFor(() => {
      expect(mockChangePassword).toHaveBeenCalledWith('old-secret-123', 'new-secret-456', 'new-secret-456');
      expect(onSuccessMessage).toHaveBeenCalledWith('Password updated successfully.');
    });
  });

  it('allows Main Company Accountant to view reset queue, protect self/main-accountants, and create account with one-time password', async () => {
    mockUseAuth.mockReturnValue({
      user: { id: 'acc-self', roles: ['accountant'] },
      currentCompany: {
        id: 'comp-1',
        name: 'Test Motors',
        company_wide_roles: ['accountant'],
      },
    });
    mockBranches.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{ id: 'br-1', tenant_id: 'comp-1', name: 'Kochi' }],
    });
    mockListCompanyAccounts.mockResolvedValue({
      results: [
        {
          id: 'acc-self',
          login_id: 'main-acc',
          email: 'main@test.com',
          first_name: 'Main',
          last_name: 'Acc',
          roles: ['accountant'],
          company_wide_roles: ['accountant'],
          branches: [],
          is_active: true,
          must_change_password: false,
          created_at: '2026-01-01T00:00:00Z',
        },
        {
          id: 'acc-other-main',
          login_id: 'other-main',
          email: 'other@test.com',
          first_name: '',
          last_name: '',
          roles: ['accountant'],
          company_wide_roles: ['accountant'],
          branches: [],
          is_active: true,
          must_change_password: false,
          created_at: '2026-01-01T00:00:00Z',
        },
        {
          id: 'inv-1',
          login_id: 'inv-user',
          email: 'inv@test.com',
          first_name: '',
          last_name: '',
          roles: ['investor'],
          company_wide_roles: ['investor'],
          branches: [],
          is_active: true,
          must_change_password: false,
          created_at: '2026-01-01T00:00:00Z',
        },
      ],
    });
    mockListPasswordResetRequests.mockResolvedValue({
      results: [
        {
          id: 'req-1',
          user_id: 'inv-1',
          login_id: 'inv-user',
          requested_login_id: 'inv-user',
          email: 'inv@test.com',
          first_name: '',
          last_name: '',
          note: 'Forgot phone password',
          status: 'PENDING',
          created_at: '2026-01-02T00:00:00Z',
        },
      ],
    });
    mockProvisionAccount.mockResolvedValue({
      id: 'new-branch-acc',
      temporary_password: 'temp-password-once-xyz',
    });

    const onSuccessMessage = vi.fn();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <SettingsAdminView
          initialTab="users-access"
          data={initialData}
          currentThemePalette="default"
          onSelectThemePalette={vi.fn()}
          onUpdateData={vi.fn()}
          onOpenFormModal={vi.fn()}
          onSuccessMessage={onSuccessMessage}
          showNonThemeTabs={false}
          showBranchesTab={true}
        />
      </QueryClientProvider>
    );

    expect(await screen.findByText('Pending Reset Requests (1)')).toBeInTheDocument();
    expect(screen.getByText('Note: Forgot phone password')).toBeInTheDocument();
    expect((await screen.findAllByText('inv-user')).length).toBeGreaterThanOrEqual(2);

    const resetButtons = screen.getAllByRole('button', { name: 'Reset Password' });
    // 1 in Pending Reset Requests + 3 rows in table (first 2 disabled: self + other main accountant)
    expect(resetButtons[1]).toBeDisabled();
    expect(resetButtons[2]).toBeDisabled();
    expect(resetButtons[3]).not.toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: '+ Create Account' }));
    fireEvent.change(screen.getByLabelText('Role *'), { target: { value: 'accountant' } });
    fireEvent.change(screen.getByLabelText('Login ID *'), { target: { value: 'kochi-acc' } });
    fireEvent.change(screen.getByLabelText('Email *'), { target: { value: 'kochi@test.com' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create Account' }));

    expect(await screen.findByText('Select a Branch for a Branch Accountant.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Branch *'), { target: { value: 'br-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create Account' }));

    await waitFor(() => {
      expect(mockProvisionAccount).toHaveBeenCalledWith({
        tenant_id: 'comp-1',
        role: 'accountant',
        branch_id: 'br-1',
        login_id: 'kochi-acc',
        email: 'kochi@test.com',
        first_name: '',
        last_name: '',
      });
    });

    expect(await screen.findByText('temp-password-once-xyz')).toBeInTheDocument();
    expect(screen.getByText(/Shown only once:/)).toBeInTheDocument();
  });
});
