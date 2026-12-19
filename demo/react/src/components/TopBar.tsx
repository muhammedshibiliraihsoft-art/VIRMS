import React, { useState } from 'react';
import {
  Search,
  RefreshCw,
  Sun,
  Moon,
  ChevronDown,
  Check,
  Menu,
  SlidersHorizontal,
  LogOut,
  X,
  Zap,
} from 'lucide-react';
import { Garage } from '../types';
import type { NavGroup } from '../data/navigationRegistry';
import { getRoleQuickSections } from '../data/roleNavigation';
import type { BranchSummary } from '../api/types';
import { useLanguage } from '../i18n/LanguageContext';
import { WebPushToggle } from './shared/WebPushToggle';

export interface TopBarProps {
  activeTab: string;
  onSelectTab: (tab: string) => void;
  garages: Garage[];
  selectedGarage: string;
  onSelectGarage: (garageId: string) => void;
  theme: 'light' | 'dark';
  onToggleTheme: () => void;
  onRefresh: () => void;
  isRefreshing?: boolean;
  mobileDrawerOpen: boolean;
  onOpenSearch?: () => void;
  onOpenMobileMenu?: () => void;
  onLogout?: () => void;
  loginId?: string;
  companyId?: string;
  companyName?: string;
  companyWideRoles?: string[];
  navigationGroups: NavGroup[];
  branchContexts?: BranchSummary[];
  branchesTruncated?: boolean;
  dataSourceBadge?: React.ReactNode;
}

export const TopBar: React.FC<TopBarProps> = ({
  activeTab,
  onSelectTab,
  selectedGarage,
  onSelectGarage,
  theme,
  onToggleTheme,
  onRefresh,
  isRefreshing = false,
  mobileDrawerOpen,
  onOpenSearch,
  onOpenMobileMenu,
  onLogout,
  loginId = '',
  companyId,
  companyName = '',
  companyWideRoles = [],
  navigationGroups,
  branchContexts = [],
  branchesTruncated = false,
  dataSourceBadge,
}) => {
  const [garageMenuOpen, setGarageMenuOpen] = useState(false);
  const [actionsOpen, setActionsOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const { t, trNav } = useLanguage();

  const tabs = getRoleQuickSections(navigationGroups);

  const branchContextLabel = branchContexts
    .slice(0, 3)
    .map((branch) => `${branch.name} · Roles: ${branch.roles.length ? branch.roles.join(', ') : 'none'}`)
    .join('; ');
  const allBranchContextLabel = branchContexts
    .map((branch) => `${branch.name} · Roles: ${branch.roles.length ? branch.roles.join(', ') : 'none'}`)
    .join('; ');
  const currentGarageName =
    selectedGarage === 'all'
      ? t('nav.All Branches')
      : branchContexts.find((branch) => branch.id === selectedGarage)?.name || t('nav.All Branches');

  const branchScopedRoles = branchContexts.flatMap((branch) => branch.roles);
  const isInvestorOnly = companyWideRoles.length > 0 && companyWideRoles.every((r) => r === 'investor');
  const isOwnerOnly =
    companyWideRoles.includes('owner') &&
    !companyWideRoles.includes('accountant') &&
    !branchScopedRoles.includes('accountant');
  const isPortalOnly = isInvestorOnly || isOwnerOnly;

  return (
    <header className="relative flex items-center justify-between w-full h-10 select-none">
      {/* 1. Left: Mobile Menu Button + Brand Identity */}
      <div className="flex items-center gap-2 shrink-0">
        {!isPortalOnly && (
        <button
          onClick={onOpenMobileMenu}
          aria-expanded={mobileDrawerOpen}
          aria-controls="mobile-navigation-dialog"
          aria-haspopup="dialog"
          className="hidden p-1.5 rounded-xl text-gray-600 hover:text-black dark:text-gray-300 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-zinc-800 transition cursor-pointer"
          aria-label="Open mobile navigation menu"
        >
          <Menu className="w-4 h-4" />
        </button>
        )}

        {/* Brand Icon Badge + Account / Log Out Popover */}
        <div className="relative flex items-center gap-2">
          <button
            type="button"
            onClick={() => setAccountMenuOpen((prev) => !prev)}
            aria-expanded={accountMenuOpen}
            aria-label="Account menu and Log out"
            title="Account & Log out"
            className="flex items-center gap-2 rounded-full pr-2 py-0.5 hover:bg-white/60 dark:hover:bg-zinc-800/60 transition cursor-pointer"
          >
            <img
              src="/logo-glass.png"
              alt="Mullas Garage"
              className="w-8 h-8 rounded-full shadow-xs shrink-0"
            />
            <span className="hidden sm:inline truncate font-extrabold text-sm sm:text-base tracking-tight text-gray-950 dark:text-white">
              Mullas Garage
            </span>
          </button>

          {accountMenuOpen && (
            <div
              role="menu"
              aria-label="Account menu"
              className="absolute left-0 top-11 z-[60] w-60 rounded-2xl border border-[#0f97d0]/25 bg-white/85 p-3 shadow-2xl backdrop-blur-2xl dark:border-sky-400/20 dark:bg-slate-900/90 animate-in fade-in zoom-in-95 duration-100"
            >
              <div className="border-b border-gray-200/70 pb-2.5 dark:border-zinc-800">
                <div className="text-[10px] font-bold uppercase tracking-wider text-[#0f97d0]">Signed in</div>
                <div className="mt-0.5 truncate text-sm font-bold text-gray-950 dark:text-white">
                  {loginId || 'User'}
                </div>
                {companyName && (
                  <div className="truncate text-[11px] text-gray-500 dark:text-gray-400">{companyName}</div>
                )}
              </div>
              {onLogout && (
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setAccountMenuOpen(false);
                    onLogout();
                  }}
                  className="mt-2.5 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-rose-500/10 px-3 py-2 text-xs font-bold text-rose-600 transition hover:bg-rose-500/20 dark:bg-rose-500/15 dark:text-rose-400 cursor-pointer"
                >
                  <LogOut className="h-4 w-4" />
                  <span>Log Out</span>
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* 2. Center: Reusable Navigation Tabs (Hidden on small viewports and Portal-only views) */}
      {!isPortalOnly && (
      <nav
        aria-label="Quick section navigation"
        className="hidden lg:flex items-center gap-1 overflow-x-auto scrollbar-none px-1"
      >
        {tabs.map((tab) => {
          const groupMatch = navigationGroups.some((group) => {
            const matchesGroup =
              (tab.key === 'Overview' && group.id === 'dashboard') ||
              (tab.key === 'Vehicles' && group.id === 'vehicles') ||
              (tab.key === 'Customer Vehicles' && group.id === 'garage-operations') ||
              (tab.key === 'Inventory' && group.id === 'inventory') ||
              (tab.key === 'Investor Fund' && group.id === 'investment-management') ||
              (tab.key === 'Accounting' && group.id === 'company-accounting') ||
              (tab.key === 'Reports' && group.id === 'reports');
            return matchesGroup && group.children.some((child) => child.routeKey === activeTab);
          });
          const isActive = activeTab === tab.key || groupMatch;
          return (
            <button
              key={tab.key}
              onClick={() => onSelectTab(tab.key)}
              className={`px-3 py-1.5 rounded-full text-[11px] font-semibold transition-all whitespace-nowrap cursor-pointer ${
                isActive
                  ? 'bg-[#18181b] text-white shadow-xs dark:bg-white dark:text-black'
                  : 'text-gray-600 dark:text-gray-400 hover:text-black dark:hover:text-white hover:bg-gray-100 dark:hover:bg-zinc-800'
              }`}
            >
              {tab.shortLabel ? (
                <>
                  <span className="hidden xl:inline">{trNav(tab.label)}</span>
                  <span className="xl:hidden">{trNav(tab.shortLabel)}</span>
                </>
              ) : (
                trNav(tab.label)
              )}
            </button>
          );
        })}
      </nav>
      )}

      {/* 3. Right: Quick Entry Trigger + Unified Glass Quick-Actions Trigger + Branch Selector */}
      <div className="flex items-center gap-1 sm:gap-2 shrink-0">
        {!isInvestorOnly && navigationGroups.some((g) => g.children.some((c) => c.routeKey === 'Quick Entry')) && (
          <button
            type="button"
            onClick={() => onSelectTab('Quick Entry')}
            title="Open Centralized Quick Entry Hub"
            className={`hidden lg:inline-flex h-9 items-center gap-1 rounded-full px-2.5 sm:gap-1.5 sm:px-3 text-[11px] font-extrabold transition cursor-pointer ${
              activeTab === 'Quick Entry'
                ? 'bg-[#18181b] text-white shadow-xs dark:bg-white dark:text-black'
                : 'border border-sky-300/70 bg-sky-50/90 text-sky-700 hover:bg-sky-100 dark:border-sky-500/30 dark:bg-sky-950/50 dark:text-sky-300'
            }`}
          >
            <Zap className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Quick Entry</span>
            <span className="sm:hidden">Entry</span>
          </button>
        )}
        <span className="hidden sm:contents">{dataSourceBadge}</span>

        {/* Unified Quick-Actions Glass Trigger */}
        <button
          type="button"
          onClick={() => setActionsOpen((prev) => !prev)}
          aria-expanded={actionsOpen}
          aria-label="Open quick controls"
          title="Quick controls"
          className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-[#0f97d0]/25 bg-white/55 text-[#0f97d0] shadow-[0_2px_8px_rgba(15,23,42,0.06),inset_0_1px_1px_rgba(255,255,255,0.75)] backdrop-blur-xl transition hover:scale-105 hover:bg-white/75 dark:border-sky-400/20 dark:bg-white/10 dark:text-sky-400 cursor-pointer"
        >
          <SlidersHorizontal className="h-4.5 w-4.5" />
        </button>

        {/* Right-to-Left Expanding Glass Quick-Actions Popover Bar */}
        {actionsOpen && (
          <div
            role="toolbar"
            aria-label="Quick controls"
            className="absolute right-0 top-0 z-[60] flex items-center gap-2 rounded-full border border-[#0f97d0]/25 bg-white/60 px-2 py-1 shadow-[0_8px_24px_rgba(15,23,42,0.10),inset_0_1px_1px_rgba(255,255,255,0.75)] backdrop-blur-2xl dark:border-sky-400/20 dark:bg-slate-900/75 animate-in fade-in slide-in-from-right-4 duration-150"
          >
            {!isPortalOnly && (
              <button
                type="button"
                onClick={() => {
                  setActionsOpen(false);
                  onOpenSearch?.();
                }}
                title="Search"
                aria-label="Search"
                className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-[#0f97d0]/20 bg-white/55 text-slate-900 shadow-[0_2px_6px_rgba(15,23,42,0.06),inset_0_1px_1px_rgba(255,255,255,0.7)] backdrop-blur-xl transition hover:scale-105 hover:bg-white/80 dark:border-sky-400/20 dark:bg-white/10 dark:text-white cursor-pointer"
              >
                <Search className="h-5 w-5" />
              </button>
            )}

            <button
              type="button"
              onClick={onRefresh}
              disabled={isRefreshing}
              title={isRefreshing ? 'Refreshing data...' : 'Refresh data'}
              aria-label="Refresh data"
              className={`inline-flex h-10 w-10 items-center justify-center rounded-full border border-[#0f97d0]/20 bg-white/55 text-slate-900 shadow-[0_2px_6px_rgba(15,23,42,0.06),inset_0_1px_1px_rgba(255,255,255,0.7)] backdrop-blur-xl transition hover:scale-105 hover:bg-white/80 dark:border-sky-400/20 dark:bg-white/10 dark:text-white cursor-pointer ${
                isRefreshing ? 'opacity-50 cursor-not-allowed' : ''
              }`}
            >
              <RefreshCw className={`h-5 w-5 ${isRefreshing ? 'animate-spin text-[#0f97d0]' : ''}`} />
            </button>

            <button
              type="button"
              onClick={onToggleTheme}
              title={`Switch to ${theme === 'light' ? 'dark' : 'light'} theme`}
              aria-label={`Switch to ${theme === 'light' ? 'dark' : 'light'} theme`}
              className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-[#0f97d0]/20 bg-white/55 text-slate-900 shadow-[0_2px_6px_rgba(15,23,42,0.06),inset_0_1px_1px_rgba(255,255,255,0.7)] backdrop-blur-xl transition hover:scale-105 hover:bg-white/80 dark:border-sky-400/20 dark:bg-white/10 dark:text-white cursor-pointer"
            >
              {theme === 'light' ? (
                <Moon className="h-5 w-5 text-slate-800" />
              ) : (
                <Sun className="h-5 w-5 text-amber-400" />
              )}
            </button>

            {companyId && (
              <WebPushToggle
                roleScope={isInvestorOnly ? 'investor' : 'owner'}
                companyId={companyId}
                authenticated
                iconOnly
              />
            )}

            {onLogout && (
              <button
                type="button"
                onClick={() => {
                  setActionsOpen(false);
                  onLogout();
                }}
                aria-label="Log Out"
                title="Log Out"
                className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-rose-300/60 bg-rose-50/70 text-rose-600 shadow-[0_2px_6px_rgba(15,23,42,0.05),inset_0_1px_1px_rgba(255,255,255,0.65)] backdrop-blur-xl transition hover:scale-105 hover:bg-rose-100 dark:border-rose-500/30 dark:bg-rose-950/50 dark:text-rose-400 cursor-pointer"
              >
                <LogOut className="h-5 w-5" />
              </button>
            )}

            <button
              type="button"
              onClick={() => setActionsOpen(false)}
              aria-label="Close quick controls"
              title="Close"
              className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-[#0f97d0]/20 bg-white/45 text-slate-700 shadow-[0_2px_6px_rgba(15,23,42,0.05),inset_0_1px_1px_rgba(255,255,255,0.65)] backdrop-blur-xl transition hover:scale-105 hover:bg-white/75 hover:text-slate-950 dark:border-sky-400/20 dark:bg-white/10 dark:text-gray-200 cursor-pointer"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        )}

        {/* Garage Filter Selector Dropdown (Hidden for Investor-only portal) */}
        {!isInvestorOnly && (
        <div className="relative">
          <button
            onClick={() => setGarageMenuOpen(!garageMenuOpen)}
            aria-expanded={garageMenuOpen}
            aria-haspopup="true"
            aria-label={`Filter prototype garage data. Current: ${currentGarageName}. Signed in as ${loginId || 'user'}. Company: ${companyName || 'unavailable'}.`}
            title={`Signed in as ${loginId || 'user'} · Company: ${companyName || 'unavailable'}`}
            className="flex items-center gap-2 pl-1 pr-2.5 py-1 rounded-full bg-white dark:bg-zinc-800 border border-gray-200/80 dark:border-zinc-700 hover:border-gray-300 dark:hover:border-zinc-600 transition cursor-pointer shadow-2xs"
          >
            <div aria-hidden="true" className="w-7 h-7 rounded-full bg-gradient-to-tr from-stone-800 to-stone-600 text-white flex items-center justify-center text-[10px] font-bold overflow-hidden shrink-0">
              OP
            </div>
            <div className="text-left hidden md:block min-w-0 max-w-[110px]">
              <div className="truncate text-[10px] font-bold text-gray-900 dark:text-white leading-tight">
                {currentGarageName}
              </div>
              <div className="text-[8px] text-gray-600 dark:text-gray-400 leading-tight hidden xl:block">
                {loginId || 'Signed in'}
              </div>
            </div>
            <ChevronDown className="w-3 h-3 text-gray-400 shrink-0" />
          </button>

          {/* Garage Dropdown Menu */}
          {garageMenuOpen && (
            <div
              role="menu"
              className="absolute right-0 mt-2 w-56 bg-white dark:bg-zinc-900 rounded-2xl shadow-xl border border-gray-100 dark:border-zinc-800 p-1.5 z-50 animate-in fade-in zoom-in-95 duration-100"
            >
              {companyName && (
                <div className="border-b border-gray-100 px-3 pb-2 pt-1 dark:border-zinc-800">
                  <div className="text-[9px] font-bold uppercase tracking-wider text-gray-400">Company</div>
                  <div className="truncate text-xs font-semibold text-gray-800 dark:text-gray-100" title={companyName}>{companyName}</div>
                  {companyWideRoles.length > 0 && (
                    <div className="mt-0.5 truncate text-[10px] text-gray-500 dark:text-gray-400" title={companyWideRoles.join(', ')}>
                      Company-wide roles: {companyWideRoles.join(', ')}
                    </div>
                  )}
                  <div className="mt-0.5 truncate text-[10px] text-gray-500 dark:text-gray-400" title={allBranchContextLabel}>
                    Branch context: {branchContextLabel || 'no summaries returned'}
                  </div>
                  {(branchContexts.length > 3 || branchesTruncated) && (
                    <div className="text-[10px] text-gray-500 dark:text-gray-400">More Branch context is available.</div>
                  )}
                </div>
              )}
              <div className="px-3 py-1.5 text-[9px] font-bold uppercase tracking-wider text-gray-400">
                Authorized branches
              </div>
              <button
                role="menuitem"
                onClick={() => {
                  onSelectGarage('all');
                  setGarageMenuOpen(false);
                }}
                className={`w-full flex items-center justify-between px-3 py-1.5 text-xs font-semibold rounded-xl text-left transition cursor-pointer ${
                  selectedGarage === 'all'
                    ? 'bg-gray-100 dark:bg-zinc-800 text-black dark:text-white font-bold'
                    : 'text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-zinc-800/50'
                }`}
              >
                <span>All Branches (Company-wide)</span>
                {selectedGarage === 'all' && <Check className="w-3.5 h-3.5 text-[var(--theme-primary)]" />}
              </button>
              {branchContexts.map((branch) => (
                <button
                  key={branch.id}
                  role="menuitem"
                  onClick={() => {
                    onSelectGarage(branch.id);
                    setGarageMenuOpen(false);
                  }}
                  className={`w-full flex items-center justify-between px-3 py-1.5 text-xs font-semibold rounded-xl text-left transition cursor-pointer ${
                    selectedGarage === branch.id
                      ? 'bg-gray-100 dark:bg-zinc-800 text-black dark:text-white font-bold'
                      : 'text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-zinc-800/50'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="truncate">{branch.name}</div>
                    <div className="truncate text-[10px] text-gray-400 font-normal">
                      {branch.roles.length ? branch.roles.join(', ') : 'Authorized branch'}
                    </div>
                  </div>
                  {selectedGarage === branch.id && <Check className="w-3.5 h-3.5 shrink-0 text-[var(--theme-primary)]" />}
                </button>
              ))}
            </div>
          )}
        </div>
        )}
      </div>
    </header>
  );
};
