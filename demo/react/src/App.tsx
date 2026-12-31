import React, { useState, useEffect, useMemo } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { authApi } from './api/authApi';
import type { PendingConfirmationItem } from './api/accountingApi';
import { useAuth } from './auth/AuthContext';
import { AppShell } from './components/AppShell';
import { RolePresentationProvider } from './auth/RolePresentationContext';
import {
  getInitialDashboardView,
  getRoleDashboardViews,
  getRoleNavigation,
  isInvestorOnlyRole,
  isOwnerOnlyRole,
  isRoleRouteVisible,
} from './data/roleNavigation';
import { PrimaryBalanceCard } from './components/PrimaryBalanceCard';
import { MetricGrid } from './components/MetricCard';
import { PerformanceChart } from './components/PerformanceChart';
import { InvestorUtilizationCard } from './components/InvestorUtilizationCard';
import { RecentActivityTable } from './components/RecentActivityTable';
import { DashboardHeader } from './components/dashboard/DashboardHeader';
import { DashboardSkeleton } from './components/dashboard/DashboardSkeleton';
import { DashboardOverviewView } from './components/dashboard/DashboardOverviewView';
import {
  DashboardViewId,
  AutoRefreshInterval,
  DASHBOARD_VIEWS,
} from './types/dashboard';
import {
  getCachedDashboardData,
  isDashboardCacheFresh,
  setCachedDashboardData,
  invalidateDashboardCache,
} from './services/dashboardCacheService';
import { QuickActionModal } from './components/QuickActionModal';

const CompanyAccountingView = React.lazy(() =>
  import('./components/shared/CompanyAccountingView').then((module) => ({
    default: module.CompanyAccountingView,
  }))
);
const Phase5WorkspaceView = React.lazy(() =>
  import('./components/shared/Phase5WorkspaceView').then((module) => ({
    default: module.Phase5WorkspaceView,
  }))
);
const InvestorPortalView = React.lazy(() =>
  import('./components/shared/InvestorPortalView').then((module) => ({
    default: module.InvestorPortalView,
  }))
);
const OwnerPortalView = React.lazy(() =>
  import('./components/shared/OwnerPortalView').then((module) => ({
    default: module.OwnerPortalView,
  }))
);
const GarageRevenueView = React.lazy(() =>
  import('./components/shared/GarageRevenueView').then((module) => ({
    default: module.GarageRevenueView,
  }))
);
const QuickEntryHubView = React.lazy(() =>
  import('./components/shared/QuickEntryHubView').then((module) => ({
    default: module.QuickEntryHubView,
  }))
);
const AllVehiclesView = React.lazy(() =>
  import('./components/AllVehiclesView').then((module) => ({
    default: module.AllVehiclesView,
  }))
);
const LabourWorkspace = React.lazy(() =>
  import('./components/shared/LabourWorkspace').then((module) => ({
    default: module.LabourWorkspace,
  }))
);
const PendingViewPlaceholder = React.lazy(() =>
  import('./components/PendingViewPlaceholder').then((module) => ({
    default: module.PendingViewPlaceholder,
  }))
);
const ReportShell = React.lazy(() =>
  import('./components/shared/ReportShell').then((module) => ({
    default: module.ReportShell,
  }))
);
const InventoryPage = React.lazy(() =>
  import('./components/shared/InventoryPage').then((module) => ({
    default: module.InventoryPage,
  }))
);
const CompanyResultView = React.lazy(() =>
  import('./components/shared/CompanyResultView').then((module) => ({
    default: module.CompanyResultView,
  }))
);
const InvestorProfitReviewView = React.lazy(() =>
  import('./components/shared/InvestorProfitReviewView').then((module) => ({
    default: module.InvestorProfitReviewView,
  }))
);
const SettingsAdminView = React.lazy(() =>
  import('./components/shared/SettingsAdminView').then((module) => ({
    default: module.SettingsAdminView,
  }))
);
const SharedFormModal = React.lazy(() =>
  import('./components/shared/SharedFormModal').then((module) => ({
    default: module.SharedFormModal,
  }))
);
import type { FormModalType } from './components/shared/SharedFormModal';
import {
  getStoredThemePalette,
  setStoredThemePalette,
  applyThemePalette,
  THEME_REGISTRY,
} from './theme/themeRegistry';
import {
  initialData,
  initialGarages,
  initialInvestors,
  initialVehicles,
  initialJobs,
  initialBatches,
  initialSales,
  initialActivities,
} from './data/mockData';
import { ActivityItem, Job, Data, Vehicle } from './types';
import { StatusMessage, StatusMessageType } from './types/statusMessage';
import type { BranchSummary } from './api/types';

export interface AppProps {
  onLogout?: () => void;
  loginId?: string;
  companyName?: string;
  companyWideRoles?: string[];
  branchContexts?: BranchSummary[];
  branchesTruncated?: boolean;
}

export function App({ onLogout, loginId, companyName, companyWideRoles, branchContexts, branchesTruncated }: AppProps = {}) {
  const queryClient = useQueryClient();
  const { status, user, currentCompany } = useAuth();
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [themePalette, setThemePalette] = useState<string>(getStoredThemePalette);
  const branchScopedRoles = branchContexts?.flatMap((branch) => branch.roles) ?? [];
  const [activeRoute, setActiveRoute] = useState<string>(() => {
    const nav = getRoleNavigation(companyWideRoles, branchScopedRoles);
    const defaultRoute = nav[0]?.children[0]?.routeKey ?? '';
    try {
      const fromUrl = new URLSearchParams(window.location.search).get('route');
      const fromStorage = window.sessionStorage.getItem('virms:activeRoute');
      const candidate = fromUrl || fromStorage;
      if (candidate && isRoleRouteVisible(nav, candidate, companyWideRoles)) {
        return candidate;
      }
    } catch {}
    if (
      typeof window !== 'undefined' &&
      window.innerWidth < 1024 &&
      isRoleRouteVisible(nav, 'Quick Entry', companyWideRoles)
    ) {
      return 'Quick Entry';
    }
    return defaultRoute;
  });
  const [activeTab, setActiveTab] = useState<string>(() =>
    activeRoute === 'Dashboard' || activeRoute === 'Overview' || !activeRoute ? 'Overview' : activeRoute
  );
  const [selectedGarage, setSelectedGarage] = useState<string>('all');
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [statusMessages, setStatusMessages] = useState<StatusMessage[]>([]);
  const [openVehicleRegistration, setOpenVehicleRegistration] = useState(false);
  const [registerVehicleId, setRegisterVehicleId] = useState<string | null>(null);
  const [pendingTarget, setPendingTarget] = useState<{
    vehicleId: string;
    vehicleSearch?: string;
    jobId?: string;
    highlightAction:
      | 'set_charge'
      | 'add_receipt'
      | 'capital_recovery'
      | 'result_confirmation'
      | 'refund_review';
  } | null>(null);

  // Switchable Dashboard Views & Performance-Safe Cache State (Overview is official locked default)
  const [dashboardViewId, setDashboardViewId] = useState<DashboardViewId>(() =>
    getInitialDashboardView(window.location.search, companyWideRoles)
  );
  const [isRefreshingDashboard, setIsRefreshingDashboard] = useState<boolean>(false);
  const [autoRefreshInterval, setAutoRefreshInterval] = useState<AutoRefreshInterval>(0);
  const [cacheMeta, setCacheMeta] = useState<Record<DashboardViewId, { lastFetchedAt: number }>>({
    overview: { lastFetchedAt: Date.now() },
    operations: { lastFetchedAt: 0 },
    analytics: { lastFetchedAt: 0 },
    financial: { lastFetchedAt: 0 },
  });

  const handleSelectDashboardView = (view: DashboardViewId) => {
    if (!getRoleDashboardViews(companyWideRoles).includes(view)) return;
    setDashboardViewId(view);
    try {
      const url = new URL(window.location.href);
      if (view === 'overview') {
        url.searchParams.delete('view');
      } else {
        url.searchParams.set('view', view);
      }
      window.history.replaceState(null, '', url.pathname + (url.search ? url.search : ''));
    } catch {}

    // Check cache freshness for this view & garage
    const cached = getCachedDashboardData(view, selectedGarage);
    if (!cached || !isDashboardCacheFresh(cached)) {
      setCachedDashboardData(view, selectedGarage, { timestamp: Date.now() });
      setCacheMeta((prev) => ({
        ...prev,
        [view]: { lastFetchedAt: Date.now() },
      }));
    }
  };

  const handleRefreshActiveDashboard = async () => {
    if (!getRoleDashboardViews(companyWideRoles).includes(dashboardViewId)) return;
    if (isRefreshingDashboard) return;
    setIsRefreshingDashboard(true);
    if (dashboardViewId === 'overview' && user && currentCompany) {
      const userId = user.id;
      const companyId = currentCompany.id;
      try {
        await queryClient.refetchQueries({
          type: 'active',
          predicate: ({ queryKey: key }) => key[1] === userId && key[2] === companyId && (
            (key[0] === 'garage' && key[3] === 'jobs' && key[4] === 'dashboard-summary') ||
            (key[0] === 'companies' && (
              (key[3] === 'vehicle-management' && key[4] === 'operational-summary') ||
              (key[3] === 'phase5' && key[4] === 'fund-summary') ||
              (key[3] === 'accounting' && ['accounts', 'events', 'monthly-trend'].includes(String(key[4])))
            ))
          ),
        }, { throwOnError: true });
        setCacheMeta((previous) => ({ ...previous, overview: { lastFetchedAt: Date.now() } }));
      } catch {
        showStatusMessage('error', 'Dashboard could not refresh', 'Check Company access and try again.', 4000);
      } finally {
        setIsRefreshingDashboard(false);
      }
      return;
    }
    invalidateDashboardCache(dashboardViewId, selectedGarage);
    await new Promise((r) => setTimeout(r, 450));
    setCachedDashboardData(dashboardViewId, selectedGarage, { timestamp: Date.now() });
    setCacheMeta((prev) => ({
      ...prev,
      [dashboardViewId]: { lastFetchedAt: Date.now() },
    }));
    setIsRefreshingDashboard(false);
    showStatusMessage(
      'info',
      'Prototype dashboard refreshed',
      'Displayed metrics are synthetic demo values, not live Company data.',
      4000
    );
  };

  const handleSelectThemePalette = (paletteId: string) => {
    setThemePalette(paletteId);
    setStoredThemePalette(paletteId);
    applyThemePalette(paletteId);
    const themeName = THEME_REGISTRY[paletteId]?.name ?? paletteId;
    showStatusMessage('success', `Theme switched to ${themeName}. System palette updated.`, undefined, 3000);
  };

  // Unified Canonical Demo Data State
  const [data, setData] = useState<Data>(initialData);
  const [activities, setActivities] = useState<ActivityItem[]>(initialActivities);

  const isCompanyWideBranchReader = Boolean(
    currentCompany?.company_wide_roles.includes('owner') ||
      currentCompany?.company_wide_roles.includes('accountant')
  );
  const backendBranchesQuery = useQuery({
    queryKey: ['companies', currentCompany?.id ?? null, 'branches'] as const,
    queryFn: ({ signal }) =>
      isCompanyWideBranchReader && typeof authApi.phase5Branches === 'function'
        ? authApi.phase5Branches(currentCompany!.id, 1, signal)
        : authApi.branches(currentCompany!.id, 1, signal),
    enabled: Boolean(currentCompany?.id),
    retry: false,
  });

  useEffect(() => {
    const liveBranches = backendBranchesQuery.data?.results;
    if (!currentCompany?.id || !liveBranches) return;
    const mappedGarages = liveBranches.map((branch) => ({
      id: branch.id,
      name: branch.name,
      location: companyName || currentCompany.name || 'Company Branch',
      active: true,
    }));
    setData((prev) => {
      const sameLength = prev.garages.length === mappedGarages.length;
      const sameItems =
        sameLength &&
        prev.garages.every(
          (g, idx) => g.id === mappedGarages[idx].id && g.name === mappedGarages[idx].name
        );
      if (sameItems) return prev;
      return { ...prev, garages: mappedGarages };
    });
    setSelectedGarage((current) =>
      current !== 'all' && !liveBranches.some((b) => b.id === current) ? 'all' : current
    );
  }, [backendBranchesQuery.data?.results, companyName, currentCompany?.id, currentCompany?.name]);

  const effectiveBranchContexts = useMemo(() => {
    const liveBranches = backendBranchesQuery.data?.results;
    if (!liveBranches || liveBranches.length === 0) return branchContexts;
    const existingById = new Map((branchContexts ?? []).map((b) => [b.id, b]));
    return liveBranches.map((branch) => {
      const existing = existingById.get(branch.id);
      return {
        id: branch.id,
        name: branch.name,
        roles: existing?.roles ?? companyWideRoles ?? [],
      };
    });
  }, [backendBranchesQuery.data?.results, branchContexts, companyWideRoles]);

  // Modal State
  const [formModalState, setFormModalState] = useState<{
    isOpen: boolean;
    type: FormModalType | null;
    context?: Record<string, any>;
  }>({
    isOpen: false,
    type: null,
  });
  const roleNavigation = getRoleNavigation(companyWideRoles, branchScopedRoles);
  const activeRouteAllowed = isRoleRouteVisible(roleNavigation, activeRoute, companyWideRoles);
  const investorOnly = isInvestorOnlyRole(companyWideRoles);
  const ownerOnly = isOwnerOnlyRole(companyWideRoles, branchScopedRoles);

  // Synchronize active theme palette with root CSS tokens (default Portals to Metallic Blue)
  useEffect(() => {
    applyThemePalette((investorOnly || ownerOnly) && themePalette === 'orange' ? 'metallic-blue' : themePalette);
    document.documentElement.style.colorScheme = theme;
    const metaColorScheme = document.querySelector('meta[name="color-scheme"]');
    if (metaColorScheme) {
      metaColorScheme.setAttribute('content', theme);
    }
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      metaTheme.setAttribute('content', theme === 'dark' ? '#09090b' : '#f8fafd');
    }
  }, [themePalette, investorOnly, ownerOnly, theme]);
  const allowedDashboardViews = getRoleDashboardViews(companyWideRoles);
  const dashboardViewForRole = allowedDashboardViews.includes(dashboardViewId)
    ? dashboardViewId
    : 'overview';

  // Extract core entities for convenience
  const { garages, vehicles, jobs } = data;

  // Status Message Helper
  const showStatusMessage = (
    type: StatusMessageType,
    message: string,
    description?: string,
    duration = 4000
  ) => {
    const id = 'msg-' + Date.now() + '-' + Math.random().toString(36).substring(2, 6);
    const newMsg: StatusMessage = { id, type, message, description, duration };
    setStatusMessages((prev) => [...prev, newMsg]);

    if (duration > 0) {
      setTimeout(() => {
        setStatusMessages((prev) => prev.filter((m) => m.id !== id));
      }, duration);
    }
  };

  const handleDismissStatus = (id: string) => {
    setStatusMessages((prev) => prev.filter((m) => m.id !== id));
  };

  const handleLogout = async () => {
    if (!onLogout) {
      showStatusMessage('warning', 'Logged out of demo session', undefined, 3000);
      return;
    }
    try {
      await onLogout();
    } catch {
      showStatusMessage(
        'warning',
        'Sign out was not confirmed',
        'The session was rechecked. You are still signed in if the server confirms it.',
        6000
      );
    }
  };

  const toggleTheme = () => {
    setTheme((prev) => (prev === 'light' ? 'dark' : 'light'));
  };

  const handleSelectRoute = (routeKey: string) => {
    if (!isRoleRouteVisible(roleNavigation, routeKey, companyWideRoles)) return;
    setActiveRoute(routeKey);
    setRegisterVehicleId(null);
    setPendingTarget(null);
    setOpenVehicleRegistration(false);
    try {
      window.sessionStorage.setItem('virms:activeRoute', routeKey);
      const url = new URL(window.location.href);
      if (routeKey === 'Dashboard' || routeKey === 'Overview') {
        url.searchParams.delete('route');
      } else {
        url.searchParams.set('route', routeKey);
        url.searchParams.delete('view');
      }
      window.history.replaceState(null, '', url.pathname + (url.search ? url.search : ''));
    } catch {}
    if (routeKey === 'Dashboard' || routeKey === 'Overview') {
      setActiveTab('Overview');
      setDashboardViewId('overview');
    } else {
      setActiveTab(routeKey);
    }
  };

  const handleSelectGarage = (garageId: string) => {
    setSelectedGarage(garageId);
    const garageName =
      garageId === 'all'
        ? 'All Garages (Consolidated)'
        : garages.find((g) => g.id === garageId)?.name || 'Central Garage';
    showStatusMessage(
      'info',
      `Prototype garage filter: ${garageName}`,
      'This filters synthetic demo records only; it does not select an authorized Branch.',
      4000
    );
  };

  // Truthful prototype local data refresh
  const handleRefresh = async () => {
    if (isRefreshing) return;
    setIsRefreshing(true);
    const loadingId = 'loading-' + Date.now();
    setStatusMessages((prev) => [
      ...prev,
      {
        id: loadingId,
        type: 'loading',
        message: 'Refreshing prototype data...',
        description: 'Re-syncing local dataset',
      },
    ]);

    await new Promise((resolve) => setTimeout(resolve, 250));
    if (status === 'authenticated' && currentCompany) {
      await queryClient.invalidateQueries();
      setIsRefreshing(false);
      setStatusMessages((prev) => prev.filter((m) => m.id !== loadingId));
      showStatusMessage('success', 'Workspace refreshed', 'All live company records re-synced from server.', 3000);
      return;
    }
    setData(initialData);
    setActivities(initialActivities);

    setIsRefreshing(false);
    setStatusMessages((prev) => prev.filter((m) => m.id !== loadingId));
    showStatusMessage('success', 'Prototype data refreshed', 'Local records synchronized with baseline', 3000);
  };

  const handleSelectPendingItem = (item: PendingConfirmationItem) => {
    const vehicleSearch = item.title.split(' · ')[0]?.trim() || undefined;
    let nextTarget: {
      vehicleId: string;
      vehicleSearch?: string;
      jobId?: string;
      highlightAction:
        | 'set_charge'
        | 'add_receipt'
        | 'capital_recovery'
        | 'result_confirmation'
        | 'refund_review';
    } | null = null;
    if (item.target_vehicle_id) {
      if (item.target_route === 'Customer Vehicles' && item.id.startsWith('garage-unbilled:')) {
        nextTarget = {
          vehicleId: item.target_vehicle_id,
          vehicleSearch,
          jobId: item.id.slice('garage-unbilled:'.length),
          highlightAction: 'set_charge',
        };
      } else if (item.target_route === 'Customer Vehicles' && item.id.startsWith('garage-unpaid:')) {
        nextTarget = {
          vehicleId: item.target_vehicle_id,
          vehicleSearch,
          jobId: item.id.slice('garage-unpaid:'.length),
          highlightAction: 'add_receipt',
        };
      } else if (item.category === 'CAPITAL_RECOVERY') {
        nextTarget = {
          vehicleId: item.target_vehicle_id,
          vehicleSearch,
          highlightAction: 'capital_recovery',
        };
      } else if (item.category === 'RESULT_CONFIRMATION') {
        nextTarget = {
          vehicleId: item.target_vehicle_id,
          vehicleSearch,
          highlightAction: 'result_confirmation',
        };
      } else if (item.category === 'REFUND_REVIEW') {
        nextTarget = {
          vehicleId: item.target_vehicle_id,
          vehicleSearch,
          highlightAction: 'refund_review',
        };
      }
    }
    handleSelectRoute(item.target_route);
    if (
      item.target_vehicle_id &&
      (item.target_route === 'Sold Vehicles' || item.target_route === 'Stock / Investor')
    ) {
      setRegisterVehicleId(item.target_vehicle_id);
    }
    if (nextTarget) {
      setPendingTarget(nextTarget);
    }
  };

  // Route Classification
  const isDashboardView = activeRoute === 'Dashboard' || activeRoute === 'Overview';
  const isGarageJobsView = activeRoute === 'Garage Jobs' || activeTab === 'Garage Jobs';
  const isVehiclesView =
    (activeRoute === 'Vehicles' ||
      activeRoute === 'All Vehicles' ||
      activeRoute === 'Stock / Investor' ||
      activeRoute === 'Customer Vehicles' ||
      activeTab === 'Vehicles') &&
    !isGarageJobsView;

  // Auto-refresh active dashboard effect (Runs only for active dashboard when tab is visible)
  useEffect(() => {
    if (autoRefreshInterval === 0 || !isDashboardView) return;
    const intervalMs = autoRefreshInterval * 60 * 1000;
    const timer = setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) return;
      handleRefreshActiveDashboard();
    }, intervalMs);
    return () => clearInterval(timer);
  }, [autoRefreshInterval, dashboardViewId, selectedGarage, isDashboardView]);

  const vehicleMode =
    activeRoute === 'Stock / Investor'
      ? 'stock-investor'
      : 'customer';

  return (
    <RolePresentationProvider companyWideRoles={companyWideRoles} branchScopedRoles={branchScopedRoles}>
    <AppShell
      activeRoute={activeRoute}
      activeTab={activeTab}
      theme={theme}
      onToggleTheme={toggleTheme}
      onSelectRoute={handleSelectRoute}
      onSelectTab={(tab) => {
        if (tab === 'Overview') {
          handleSelectRoute('Dashboard');
        } else if (tab === 'Accounting') {
          handleSelectRoute('Accounting');
        } else if (tab === 'Inventory') {
          handleSelectRoute('Inventory');
        } else if (tab === 'Reports') {
          handleSelectRoute('All Reports');
        } else if (tab === 'Vehicles') {
          handleSelectRoute('Stock / Investor');
        } else {
          handleSelectRoute(tab);
        }
      }}
      garages={garages}
      selectedGarage={selectedGarage}
      onSelectGarage={handleSelectGarage}
      onRefresh={handleRefresh}
      isRefreshing={isRefreshing}
      statusMessages={statusMessages}
      onDismissStatus={handleDismissStatus}
      onOpenSearch={() => showStatusMessage('info', 'Global search opened', undefined, 2000)}
      onOpenHelp={() => showStatusMessage('info', 'VIRMS Documentation & User Guides', undefined, 3000)}
      onLogout={handleLogout}
      loginId={loginId}
      companyId={currentCompany?.id}
      companyName={companyName}
      companyWideRoles={companyWideRoles}
      branchContexts={effectiveBranchContexts}
      branchesTruncated={branchesTruncated}
    >
      {roleNavigation.length === 0 ? (
        <div role="status" className="rounded-xl border border-gray-200 dark:border-zinc-800 p-4 text-sm text-gray-600 dark:text-gray-300">
          No business workspace is available for this account.
        </div>
      ) : !activeRouteAllowed ? (
        <div role="status" className="rounded-xl border border-gray-200 dark:border-zinc-800 p-4 text-sm text-gray-600 dark:text-gray-300">
          This page is not available for the current Company role.
        </div>
      ) : investorOnly && ['Dashboard', 'Investor Fund', 'All Vehicles', 'Stock / Investor', 'Investor Profit & Interim', 'Reconciliation & Settlement'].includes(activeRoute) ? (
        <React.Suspense key="investor-portal" fallback={<div role="status" className="rounded-xl border border-gray-200 bg-white p-4 text-xs text-gray-500 dark:border-zinc-800 dark:bg-zinc-900">Loading your private Investor workspace…</div>}>
          <InvestorPortalView routeKey={activeRoute === 'All Vehicles' ? 'Stock / Investor' : activeRoute} onNavigateRoute={handleSelectRoute} />
        </React.Suspense>
      ) : ownerOnly && activeRoute !== 'Quick Entry' ? (
        <React.Suspense key="owner-portal" fallback={<div role="status" className="rounded-xl border border-gray-200 bg-white p-4 text-xs text-gray-500 dark:border-zinc-800 dark:bg-zinc-900">Loading Owner Portal…</div>}>
          <OwnerPortalView
            routeKey={activeRoute}
            selectedGarage={selectedGarage}
            onNavigateRoute={handleSelectRoute}
            onSelectPendingItem={handleSelectPendingItem}
          />
        </React.Suspense>
      ) : isDashboardView && investorOnly ? (
        <PendingViewPlaceholder
          routeKey="Dashboard"
          onReturnToDashboard={() => handleSelectRoute('Dashboard')}
          descriptionOverride="Investor-specific dashboard data is not connected. Shared Company sample metrics are hidden."
          stateOverride="Waiting for an Investor-scoped data API; no shared Company sample data is shown."
        />
      ) : isDashboardView ? (
        <div className="space-y-4">
          {/* Centralized Switcher & Live Controls Header */}
          <DashboardHeader
            userLabel={loginId}
            activeView={dashboardViewForRole}
            availableViews={allowedDashboardViews}
            onSelectView={handleSelectDashboardView}
            lastFetchedAt={cacheMeta[dashboardViewForRole]?.lastFetchedAt}
            isRefreshing={isRefreshingDashboard}
            onRefreshActive={handleRefreshActiveDashboard}
            autoRefreshInterval={autoRefreshInterval}
            onSelectAutoRefresh={setAutoRefreshInterval}
          />

          {/* View 1: Official Approved Overview Dashboard (Image 1 Layout - Eagerly loaded default with 0 delay) */}
          {dashboardViewForRole === 'overview' && (
            <DashboardOverviewView
              onRecordReceipt={() => handleSelectRoute('Collections')}
              onNewSale={() => handleSelectRoute('Vehicle Sales')}
              onOpenAccounts={() => handleSelectRoute('Accounting')}
              onSelectRoute={handleSelectRoute}
              onSelectPendingItem={handleSelectPendingItem}
              onSelectActivity={(item) =>
                showStatusMessage('info', `Selected ${item.code}: ${item.title}`, undefined, 2500)
              }
            />
          )}

          {dashboardViewForRole !== 'overview' && (
            <React.Suspense fallback={<DashboardSkeleton />}>
              <PendingViewPlaceholder
                routeKey={dashboardViewForRole}
                onReturnToDashboard={() => handleSelectDashboardView('overview')}
                descriptionOverride="Secondary sample dashboard views are disabled to prevent mock data from appearing alongside live company figures."
                stateOverride="Use the live Overview dashboard or dedicated operational workspaces and reports."
              />
            </React.Suspense>
          )}
        </div>
      ) : activeRoute === 'Quick Entry' && !investorOnly ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Quick Entry Hub…</div>}>
          <QuickEntryHubView
            onNavigateRoute={(routeKey, vehicleId) => {
              handleSelectRoute(routeKey);
              if (vehicleId) setRegisterVehicleId(vehicleId);
            }}
            onSuccess={(title, desc) => showStatusMessage('success', title, desc, 3500)}
          />
        </React.Suspense>
      ) : isGarageJobsView ? (
        <React.Suspense key="customer-vehicles-redirect" fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Customer Vehicles…</div>}>
          <AllVehiclesView
            mode="customer"
            initialVehicleId={pendingTarget?.vehicleId ?? null}
            initialVehicleSearch={pendingTarget?.vehicleSearch ?? null}
            initialJobId={pendingTarget?.jobId ?? null}
            highlightAction={
              pendingTarget?.highlightAction === 'set_charge' ||
              pendingTarget?.highlightAction === 'add_receipt'
                ? pendingTarget.highlightAction
                : null
            }
            onClearInitialTarget={() => setPendingTarget(null)}
            onSelectRoute={handleSelectRoute}
            onRegisterVehicle={() => {
              handleSelectRoute('Stock / Investor');
              setOpenVehicleRegistration(true);
            }}
          />
        </React.Suspense>
      ) : activeRoute === 'Labour' ? (
        <React.Suspense key="labour" fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Labour workspace…</div>}>
          <LabourWorkspace />
        </React.Suspense>
      ) : (activeRoute === 'Stock / Investor' || activeRoute === 'Sold Vehicles') && !investorOnly ? (
        <React.Suspense key="phase5-vehicles" fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Vehicle workspace…</div>}>
          <Phase5WorkspaceView
            routeKey={activeRoute === 'Sold Vehicles' ? 'Sold Vehicles' : 'Stock / Investor'}
            initialVehicleId={registerVehicleId}
            highlightAction={
              pendingTarget?.highlightAction === 'capital_recovery' ||
              pendingTarget?.highlightAction === 'result_confirmation' ||
              pendingTarget?.highlightAction === 'refund_review'
                ? pendingTarget.highlightAction
                : null
            }
            onClearHighlightAction={() => setPendingTarget(null)}
            openRegistration={openVehicleRegistration}
            onRegistrationClose={() => setOpenVehicleRegistration(false)}
            onSelectRoute={handleSelectRoute}
            onOpenVehicleWorkspace={(vehicleId) => {
              setRegisterVehicleId(vehicleId);
              handleSelectRoute('Sold Vehicles');
            }}
          />
        </React.Suspense>
      ) : isVehiclesView && investorOnly ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading view…</div>}>
          <PendingViewPlaceholder
            routeKey="Stock / Investor"
            onReturnToDashboard={() => handleSelectRoute('Dashboard')}
            descriptionOverride="Investor-owned Stock Vehicles are not connected to an Investor-scoped API. Shared Company sample Vehicles are hidden."
            stateOverride="Waiting for Investor-scoped Vehicle data; no shared Company sample data is shown."
          />
        </React.Suspense>
      ) : isVehiclesView ? (
        /* Reusable Card-Based Vehicles View */
        <React.Suspense key="all-vehicles" fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Vehicles…</div>}>
          <AllVehiclesView
            mode={vehicleMode}
            initialVehicleId={vehicleMode === 'customer' ? (pendingTarget?.vehicleId ?? null) : null}
            initialVehicleSearch={vehicleMode === 'customer' ? (pendingTarget?.vehicleSearch ?? null) : null}
            initialJobId={vehicleMode === 'customer' ? (pendingTarget?.jobId ?? null) : null}
            highlightAction={
              vehicleMode === 'customer' &&
              (pendingTarget?.highlightAction === 'set_charge' ||
                pendingTarget?.highlightAction === 'add_receipt')
                ? pendingTarget.highlightAction
                : null
            }
            onClearInitialTarget={() => setPendingTarget(null)}
            onSelectRoute={handleSelectRoute}
            onRegisterVehicle={() => {
              handleSelectRoute('Stock / Investor');
              setOpenVehicleRegistration(true);
            }}
            onViewVehicleDetail={(vehicle) => {
              handleSelectRoute('Stock / Investor');
              setRegisterVehicleId(vehicle.id);
            }}
          />
        </React.Suspense>
      ) : activeRoute === 'Investor Profit & Interim' ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Investor Profit review…</div>}>
          <InvestorProfitReviewView />
        </React.Suspense>
      ) : activeRoute === 'Reconciliation & Settlement' ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Investor Profit review…</div>}>
          <InvestorProfitReviewView mode="settlement" />
        </React.Suspense>
      ) : activeRoute === 'Owner Distribution' ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Company result…</div>}>
          <CompanyResultView mode="owner" />
        </React.Suspense>
      ) : activeRoute === 'Company Result' ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Company result…</div>}>
          <CompanyResultView />
        </React.Suspense>
      ) : activeRoute === 'Items & Purchases' ||
        activeRoute === 'Stock Issues' ||
        activeRoute === 'Stock Reports' ||
        activeRoute === 'Inventory' ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Inventory…</div>}>
          <InventoryPage />
        </React.Suspense>
      ) : activeRoute === 'Investor Fund' && investorOnly ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading view…</div>}>
          <PendingViewPlaceholder
            routeKey="Investor Fund"
            onReturnToDashboard={() => handleSelectRoute('Dashboard')}
            descriptionOverride="Investor-specific Fund data is not connected. Other Investors’ sample balances are hidden."
            stateOverride="Waiting for Investor-scoped Fund data; no other Investor sample records are shown."
          />
        </React.Suspense>
      ) : activeRoute === 'Investor Fund' ||
        activeRoute === 'Investor Ledger' ||
        activeRoute === 'Vehicle Sales' ||
        activeRoute === 'Collections' ||
        activeRoute === 'Sale Corrections & Refunds' ||
        activeRoute === 'Running Capital' ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Phase 5 workspace…</div>}>
          <Phase5WorkspaceView
            routeKey={activeRoute}
            onSelectRoute={handleSelectRoute}
            onOpenVehicleWorkspace={(vehicleId) => {
              setRegisterVehicleId(vehicleId);
              handleSelectRoute('Sold Vehicles');
            }}
          />
        </React.Suspense>
      ) : activeRoute === 'Company Income' ||
        activeRoute === 'Company Expenses' ||
        activeRoute === 'Transactions' ||
        activeRoute === 'Audit & Corrections' ||
        activeRoute === 'Accounting' ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Accounting workspace…</div>}>
          <CompanyAccountingView
            routeKey={activeRoute}
            onSuccess={(message) => showStatusMessage('success', message, 'Saved to Company Accounting.', 3500)}
          />
        </React.Suspense>
      ) : activeRoute === 'Garage Revenue' ? (
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading Garage Revenue…</div>}>
          <GarageRevenueView onOpenGarageJobs={() => handleSelectRoute('Customer Vehicles')} />
        </React.Suspense>
      ) : activeRoute === 'Garages / Branches' ||
        activeRoute === 'Demo Data' ||
        activeRoute === 'Appearance & Theme' ||
        activeRoute === 'Settings' ? (
        /* Settings & Branch Administration */
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading settings…</div>}>
          <SettingsAdminView
            initialTab={
              activeRoute === 'Demo Data'
                ? 'demo-data'
                : activeRoute === 'Appearance & Theme' || activeRoute === 'Settings'
                ? 'theme-appearance'
                : 'garages-branches'
            }
            data={data}
            currentThemePalette={themePalette}
            onSelectThemePalette={handleSelectThemePalette}
            onUpdateData={setData}
            onOpenFormModal={(type, ctx) =>
              setFormModalState({ isOpen: true, type, context: ctx })
            }
            onSuccessMessage={(msg) => {
              if (msg.startsWith('Branch "')) {
                showStatusMessage('success', 'Branch updated', msg, 5000);
              } else if (
                msg.startsWith('Password ') ||
                msg.startsWith('Account ') ||
                msg.startsWith('Sessions ') ||
                msg.startsWith('Reset request ')
              ) {
                showStatusMessage('success', 'Settings updated', msg, 5000);
              } else {
                showStatusMessage('info', 'Prototype settings action completed locally', `${msg} No changes were saved to the VIRMS backend.`, 5000);
              }
            }}
            showNonThemeTabs={false}
            showBranchesTab={Boolean(currentCompany)}
          />
        </React.Suspense>
      ) : (
        /* Reports Shell (All Reports & 17 Operational Reports) */
        <React.Suspense fallback={<div role="status" className="rounded-xl border border-gray-200 p-4 text-xs text-gray-500 dark:border-zinc-800">Loading reports…</div>}>
          <ReportShell
            activeRoute={activeRoute}
            data={data}
            garages={garages}
            selectedGarage={selectedGarage}
            onSelectGarage={handleSelectGarage}
            onSelectRoute={handleSelectRoute}
          />
        </React.Suspense>
      )}

      {/* Shared Interactive Form Modal */}
      {formModalState.isOpen && (
        <React.Suspense fallback={null}>
          <SharedFormModal
            isOpen={formModalState.isOpen}
            type={formModalState.type}
            onClose={() => setFormModalState({ isOpen: false, type: null })}
            data={data}
            onUpdateData={setData}
            initialContext={formModalState.context}
            onSuccessMessage={(msg) => showStatusMessage('info', 'Prototype data changed locally only', `${msg} Not saved to the VIRMS backend.`, 5000)}
          />
        </React.Suspense>
      )}
    </AppShell>
    </RolePresentationProvider>
  );
}

export default App;
