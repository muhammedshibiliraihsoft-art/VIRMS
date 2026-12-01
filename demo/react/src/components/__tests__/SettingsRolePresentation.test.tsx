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
vi.mock('../../api/authApi', () => ({
  authApi: {
    branches: (...args: unknown[]) => mockBranches(...args),
    createBranch: (...args: unknown[]) => mockCreateBranch(...args),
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
});
