import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { QuickEntryHubView } from '../QuickEntryHubView';
import { RolePresentationProvider } from '../../../auth/RolePresentationContext';

const authFixture = vi.hoisted(() => ({ owner: false }));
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
          roles: [authFixture.owner ? 'owner' : 'accountant'],
          company_wide_roles: [authFixture.owner ? 'owner' : 'accountant'],
          branches: [{ id: '33333333-3333-4333-8333-333333333333', name: 'Main Branch', roles: [authFixture.owner ? 'owner' : 'accountant'] }],
        },
      ],
      company_context_truncated: false,
    },
    currentCompany: {
      id: '22222222-2222-4222-8222-222222222222',
      name: 'Mullas Garage',
      roles: [authFixture.owner ? 'owner' : 'accountant'],
      company_wide_roles: [authFixture.owner ? 'owner' : 'accountant'],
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
  it('shows only authorised owner quick actions and opens overtime', async () => {
    authFixture.owner = true;
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const rendered = render(<QueryClientProvider client={queryClient}><QuickEntryHubView onNavigateRoute={vi.fn()} /></QueryClientProvider>);
    try {
      expect(screen.getByRole('button', { name: 'Vehicle workers' })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Add vehicle' })).not.toBeInTheDocument();
      await userEvent.setup().click(screen.getByRole('button', { name: 'Add overtime' }));
      expect(screen.getByRole('dialog', { name: 'Overtime' })).toBeInTheDocument();
    } finally {
      rendered.unmount();
      authFixture.owner = false;
    }
  });
  it('opens customer vehicle entry from the compact mobile actions and keeps more options available', async () => {
    const originalWidth = window.innerWidth;
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 });
    try {
      const user = userEvent.setup();
      const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={queryClient}>
          <RolePresentationProvider companyWideRoles={['accountant']}>
            <QuickEntryHubView onNavigateRoute={vi.fn()} />
          </RolePresentationProvider>
        </QueryClientProvider>
      );
      const actions = within(screen.getByRole('region', { name: 'Quick actions' }));
      await user.click(actions.getByRole('button', { name: 'Add vehicle' }));
      await user.click(actions.getByRole('button', { name: 'Customer' }));
      const dialog = screen.getByRole('dialog', { name: 'Register Customer Vehicle' });
      expect(within(dialog).getByText('Register Customer Vehicle')).toBeInTheDocument();
      await user.click(within(dialog).getByRole('button', { name: 'Close' }));
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      await user.click(actions.getByRole('button', { name: 'More' }));
      expect(actions.getByRole('button', { name: 'Hide more' })).toHaveAttribute('aria-expanded', 'true');
    } finally {
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalWidth });
    }
  });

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
