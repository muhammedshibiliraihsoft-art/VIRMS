import React, { useState } from 'react';
import { SidebarRail } from './SidebarRail';
import { MobileDrawer } from './MobileDrawer';
import { MobileBottomNav } from './MobileBottomNav';
import { TopBar } from './TopBar';
import { StatusMessageLayer } from './StatusMessageLayer';
import { Garage } from '../types';
import { StatusMessage } from '../types/statusMessage';
import { getRoleNavigation } from '../data/roleNavigation';
import { getRouteDataSourceStatus } from '../data/navigationRegistry';
import type { BranchSummary } from '../api/types';
import { DemoBadge } from './shared/DemoBadge';
import { BackendBadge } from './shared/BackendBadge';
import { PwaPrompts } from './shared/PwaPrompts';
const AccountantAssistant = React.lazy(() =>
  import('./shared/AccountantAssistant').then((module) => ({
    default: module.AccountantAssistant,
  }))
);

export interface AppShellProps {
  children: React.ReactNode;
  activeRoute: string;
  activeTab: string;
  theme: 'light' | 'dark';
  onToggleTheme: () => void;
  onSelectRoute: (routeKey: string) => void;
  onSelectTab: (tabKey: string) => void;
  garages: Garage[];
  selectedGarage: string;
  onSelectGarage: (garageId: string) => void;
  onRefresh: () => void;
  isRefreshing?: boolean;
  statusMessages: StatusMessage[];
  onDismissStatus: (id: string) => void;
  onOpenSearch?: () => void;
  onOpenHelp?: () => void;
  onLogout?: () => void;
  loginId?: string;
  companyId?: string;
  companyName?: string;
  companyWideRoles?: string[];
  branchContexts?: BranchSummary[];
  branchesTruncated?: boolean;
}

export const AppShell: React.FC<AppShellProps> = ({
  children,
  activeRoute,
  activeTab,
  theme,
  onToggleTheme,
  onSelectRoute,
  onSelectTab,
  garages,
  selectedGarage,
  onSelectGarage,
  onRefresh,
  isRefreshing = false,
  statusMessages,
  onDismissStatus,
  onOpenSearch,
  onOpenHelp,
  onLogout,
  loginId,
  companyId,
  companyName,
  companyWideRoles,
  branchContexts,
  branchesTruncated,
}) => {
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);
  const branchScopedRoles = branchContexts?.flatMap((branch) => branch.roles) ?? [];
  const navigationGroups = getRoleNavigation(companyWideRoles, branchScopedRoles);
  const showPageDataSourceBadge = activeRoute !== 'Dashboard' && activeRoute !== 'Overview';
  const activeDataSource = getRouteDataSourceStatus(activeRoute);
  const isInvestorOnly = Boolean(
    companyWideRoles?.length && companyWideRoles.every((role) => role === 'investor')
  );
  const isOwnerOnly = Boolean(
    companyWideRoles?.includes('owner') &&
      !companyWideRoles.includes('accountant') &&
      !branchScopedRoles.includes('accountant')
  );
  const isPortalOnly = isInvestorOnly || isOwnerOnly;

  return (
    <div data-theme={theme} className={theme === 'dark' ? 'dark' : ''}>
      <div className="app-shell text-[#18181b] dark:text-gray-100 flex flex-col w-full transition-colors duration-200 min-h-screen min-h-[100dvh]">

        {/* Responsive Full-Width Main Workspace Container */}
        <div
          className="w-full flex-1 flex items-stretch relative"
          style={{
            paddingInline: 'clamp(10px, 1.5vw, 22px)',
            paddingTop: '4px',
            paddingBottom: 'max(clamp(10px, 1vw, 16px), env(safe-area-inset-bottom))',
            gap: 'clamp(12px, 1.5vw, 22px)',
          }}
        >
          {/* 1. Layout spacer to reserve sidebar width in normal flow so main does not move under it */}
          {!isPortalOnly && (
            <>
              <div className="hidden lg:block w-[58px] sm:w-[62px] shrink-0" aria-hidden="true" />

              {/* 2. Modern Narrow 64px Navigation Rail with Nested Flyouts (Fixed to Viewport) */}
              <SidebarRail
                navigationGroups={navigationGroups}
                activeRoute={activeRoute}
                theme={theme}
                onToggleTheme={onToggleTheme}
                onSelectRoute={onSelectRoute}
                onOpenHelp={onOpenHelp || (() => {})}
                onLogout={onLogout || (() => {})}
              />

              {/* 3. Responsive Mobile Drawer Navigation */}
              <MobileDrawer
                navigationGroups={navigationGroups}
                isOpen={mobileDrawerOpen}
                activeRoute={activeRoute}
                onClose={() => setMobileDrawerOpen(false)}
                onSelectRoute={onSelectRoute}
                onOpenHelp={onOpenHelp || (() => {})}
                onLogout={onLogout || (() => {})}
              />
            </>
          )}

          {/* 4. Main Workspace Column: Takes full remaining height and pushes footer cleanly to bottom */}
          <div className="flex-1 min-w-0 flex flex-col self-stretch">
            {/* Shared Reusable TopBar */}
            <TopBar
              activeTab={activeTab}
              onSelectTab={onSelectTab}
              garages={garages}
              selectedGarage={selectedGarage}
              onSelectGarage={onSelectGarage}
              theme={theme}
              onToggleTheme={onToggleTheme}
              onRefresh={onRefresh}
              isRefreshing={isRefreshing}
              mobileDrawerOpen={mobileDrawerOpen}
              onOpenSearch={onOpenSearch}
              onOpenMobileMenu={() => setMobileDrawerOpen(true)}
              onLogout={onLogout}
              loginId={loginId}
              companyId={companyId}
              companyName={companyName}
              companyWideRoles={companyWideRoles}
              navigationGroups={navigationGroups}
              branchContexts={branchContexts}
              branchesTruncated={branchesTruncated}
              dataSourceBadge={showPageDataSourceBadge ? (activeDataSource === 'backend' ? <BackendBadge /> : <DemoBadge />) : undefined}
            />

            {/* Main Content Area: flex-1 expands to fill available vertical space */}
            <main className={`flex-1 min-w-0 flex flex-col gap-1.5 sm:gap-2 pt-0 ${!isPortalOnly ? 'pb-20 lg:pb-0' : ''}`}>
              {children}
            </main>

            {/* 5. Minimal Subtle Footer: hidden on mobile for clean full-screen feel, shown on md+ */}
            <footer className="mt-auto pt-6 pb-2 border-t border-gray-200/50 dark:border-zinc-800/60 hidden md:flex flex-row items-center justify-between text-[11px] text-gray-400 dark:text-gray-500 gap-2 select-none">
              <div className="flex items-center gap-1.5 font-medium">
                <span className="font-bold text-gray-700 dark:text-gray-300">Mullas Garage</span>
                <span>Operations Suite · v2.4</span>
                <span>·</span>
                <span>Prototype Workspace</span>
              </div>
              <div>
                Synthetic demo dataset · Business records preserved
              </div>
            </footer>
          </div>
        </div>

        {/* 6. Shared Global Status Message Notification Layer */}
        <StatusMessageLayer
          messages={statusMessages}
          onDismiss={onDismissStatus}
        />

        {/* 7. Post-Login PWA Update Notice & Install Prompt */}
        <PwaPrompts />

        {/* 7b. Mobile Bottom Navigation (non-portal roles, < lg) */}
        {!isPortalOnly && (
          <MobileBottomNav
            navigationGroups={navigationGroups}
            activeRoute={activeRoute}
            onSelectRoute={onSelectRoute}
            onOpenMore={() => setMobileDrawerOpen(true)}
            moreOpen={mobileDrawerOpen}
          />
        )}

        {/* 8. Malayalam Accountant Assistant (all non-portal pages) */}
        {!isPortalOnly && (
          <React.Suspense fallback={null}>
            <AccountantAssistant
              activeRoute={activeRoute}
              onNavigate={onSelectRoute}
            />
          </React.Suspense>
        )}
      </div>
    </div>
  );
};
