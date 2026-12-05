import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { QuickEntryHubView } from '../QuickEntryHubView';

vi.mock('../../../auth/AuthContext', () => ({
  useAuth: () => ({
    user: {
      id: '11111111-1111-4111-8111-111111111111',
      login_id: 'accountant@mullasgarage.com',
      must_change_password: false,
      tenant_ids: ['22222222-2222-4222-8222-222222222222'],
      companies: [
        {
          id: '22222222-2222-4222-8222-222222222222',
          name: 'Mullas Garage',
          roles: ['accountant'],
          company_wide_roles: ['accountant'],
          branches: [{ id: '33333333-3333-4333-8333-333333333333', name: 'Main Branch', roles: ['accountant'] }],
        },
      ],
      company_context_truncated: false,
    },
    currentCompany: {
      id: '22222222-2222-4222-8222-222222222222',
      name: 'Mullas Garage',
      company_wide_roles: ['accountant'],
      branches: [{ id: '33333333-3333-4333-8333-333333333333', name: 'Main Branch', roles: ['accountant'] }],
    },
  }),
}));

vi.mock('../../../api/queries', async () => {
  const actual = await vi.importActual<typeof import('../../../api/queries')>('../../../api/queries');
  return {
    ...actual,
    useCompanyModuleStates: () => ({
      data: {
        modules: [
          { code: 'accounting', state: 'enabled' },
          { code: 'vehicle_management', state: 'enabled' },
          { code: 'investment', state: 'enabled' },
          { code: 'garage', state: 'enabled' },
          { code: 'labour', state: 'enabled' },
          { code: 'inventory', state: 'enabled' },
        ],
      },
    }),
  };
});

describe('QuickEntryHubView', () => {
  it('switches between Investor, Company/Garage, and Shared Inventory pools and filters actions', async () => {
    const user = userEvent.setup();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const onNavigateRoute = vi.fn();

    render(
      <QueryClientProvider client={queryClient}>
        <QuickEntryHubView onNavigateRoute={onNavigateRoute} />
      </QueryClientProvider>
    );

    expect(screen.getByText('Quick Entry Hub')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Fund Added · Investor Credit/ })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Vehicle Expense \(Repair \/ Parts\)/ }));
    expect(screen.getByText(/Search or press Enter to add/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Company & Garage Pool' }));
    expect(screen.getByRole('button', { name: /Company Expense \(Rent \/ Bills\)/ })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Shared Inventory' }));
    expect(screen.getByRole('button', { name: /Add Inventory Product/ })).toBeInTheDocument();
  });
});
