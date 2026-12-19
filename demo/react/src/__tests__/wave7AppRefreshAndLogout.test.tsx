import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';
import { clearBrowserAuthSessionState } from '../api/idempotency';
import { getCachedDashboardData, setCachedDashboardData } from '../services/dashboardCacheService';

const mocks = vi.hoisted(() => ({ useAuth: vi.fn() }));

vi.mock('../auth/AuthContext', () => ({ useAuth: mocks.useAuth }));
vi.mock('../components/shared/OwnerPortalView', () => ({
  OwnerPortalView: () => <div>Owner Portal Ready</div>,
}));
vi.mock('../components/shared/QuickEntryHubView', () => ({
  QuickEntryHubView: ({ onNavigateRoute }: { onNavigateRoute: (route: string) => void }) => (
    <div>Owner Quick Entry Ready<button onClick={() => onNavigateRoute('Dashboard')}>Back to dashboard</button></div>
  ),
}));

describe('Wave 7 TopBar refresh and browser session cleanup', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
    window.history.replaceState({}, '', '/');
  });

  it('lets an owner enter Quick Entry and return to the owner portal', async () => {
    const company = {
      id: '22222222-2222-4222-8222-222222222222', name: 'Alpha Motors', roles: ['owner'],
      company_wide_roles: ['owner'], branches: [],
    };
    mocks.useAuth.mockReturnValue({
      status: 'authenticated', user: { id: '11111111-1111-4111-8111-111111111111', companies: [company], company_context_truncated: false },
      currentCompany: company, error: null, login: vi.fn(), changePassword: vi.fn(), logout: vi.fn(), retryBootstrap: vi.fn(),
    });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={queryClient}><App companyWideRoles={['owner']} loginId="owner-user" /></QueryClientProvider>);
    expect(await screen.findByText('Owner Portal Ready')).toBeInTheDocument();
    fireEvent.click(screen.getByTitle('Open Centralized Quick Entry Hub'));
    expect(await screen.findByText('Owner Quick Entry Ready')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Back to dashboard' }));
    expect(await screen.findByText('Owner Portal Ready')).toBeInTheDocument();
  });

  it('invalidates TanStack Query caches on TopBar Refresh when authenticated', async () => {
    const userId = '11111111-1111-4111-8111-111111111111';
    const companyId = '22222222-2222-4222-8222-222222222222';
    const company = {
      id: companyId,
      name: 'Alpha Motors',
      roles: ['owner'],
      company_wide_roles: ['owner'],
      branches: [{ id: '33333333-3333-4333-8333-333333333333', name: 'Main', roles: ['owner'] }],
    };
    mocks.useAuth.mockReturnValue({
      status: 'authenticated',
      user: { id: userId, companies: [company], company_context_truncated: false },
      currentCompany: company,
      error: null,
      login: vi.fn(),
      changePassword: vi.fn(),
      logout: vi.fn(),
      retryBootstrap: vi.fn(),
    });

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');

    render(
      <QueryClientProvider client={queryClient}>
        <App companyWideRoles={['owner']} loginId="owner-user" />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Open quick controls' }));
    const refreshBtn = await screen.findByRole('button', { name: 'Refresh data' });
    fireEvent.click(refreshBtn);

    await waitFor(() => expect(invalidateSpy).toHaveBeenCalled());
  });

  it('clears virms intent keys and activeRoute alongside dashboard cache on logout cleanup', () => {
    sessionStorage.setItem('virms:activeRoute', 'Vehicle Sales');
    sessionStorage.setItem('virms.phase5.intent.comp.user.abc', 'key-1');
    sessionStorage.setItem('virms.accounting.intent.comp.user.def', 'key-2');
    sessionStorage.setItem('virms.inventory.intent.comp.ghi', 'key-3');
    sessionStorage.setItem('unrelated_session_key', 'keep-me');
    setCachedDashboardData('financial', 'all', { total: 100 });

    clearBrowserAuthSessionState();

    expect(sessionStorage.getItem('virms:activeRoute')).toBeNull();
    expect(sessionStorage.getItem('virms.phase5.intent.comp.user.abc')).toBeNull();
    expect(sessionStorage.getItem('virms.accounting.intent.comp.user.def')).toBeNull();
    expect(sessionStorage.getItem('virms.inventory.intent.comp.ghi')).toBeNull();
    expect(sessionStorage.getItem('unrelated_session_key')).toBe('keep-me');
    expect(getCachedDashboardData('financial', 'all')).not.toBeNull();
  });
});
