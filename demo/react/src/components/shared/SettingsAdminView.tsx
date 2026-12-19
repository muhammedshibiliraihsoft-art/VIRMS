import React, { useState, useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Building2,
  Database,
  Plus,
  RefreshCw,
  Download,
  Upload,
  CheckCircle2,
  AlertTriangle,
  RotateCcw,
  Palette,
  Check,
  Trash2,
  X,
  KeyRound,
  Users,
  UserPlus,
  Copy,
  ShieldAlert,
} from 'lucide-react';
import { Data } from '../../types';
import { initialData } from '../../data/mockData';
import { FormModalType } from './SharedFormModal';
import { THEME_REGISTRY, DEFAULT_THEME_ID } from '../../theme/themeRegistry';
import { DemoBadge } from './DemoBadge';
import { useAuth } from '../../auth/AuthContext';
import { useLanguage } from '../../i18n/LanguageContext';
import { authApi } from '../../api/authApi';
import { istDateString } from '../../utils/istDate';
import { ApiError } from '../../api/apiError';
import { queryKeys } from '../../api/queryKeys';
import { CompanyAccountSummary, ProvisionAccountInput } from '../../api/types';
import { useCompanyModuleStates } from '../../api/queries';
import {
  LockedTableShell,
  LOCKED_TABLE_TBODY_CLASS,
  LOCKED_TABLE_THEAD_CLASS,
} from './LockedTableShell';

export type SettingsTabType =
  | 'garages-branches'
  | 'modules'
  | 'users-access'
  | 'theme-appearance'
  | 'demo-data';

interface SettingsAdminViewProps {
  initialTab?: SettingsTabType;
  data: Data;
  currentThemePalette: string;
  onSelectThemePalette: (themeId: string) => void;
  onUpdateData: (updater: (prev: Data) => Data) => void;
  onOpenFormModal: (type: FormModalType, initialContext?: Record<string, any>) => void;
  onSuccessMessage: (msg: string) => void;
  showNonThemeTabs?: boolean;
  showBranchesTab?: boolean;
}

export const SettingsAdminView: React.FC<SettingsAdminViewProps> = ({
  initialTab = 'garages-branches',
  data,
  currentThemePalette,
  onSelectThemePalette,
  onUpdateData,
  onSuccessMessage,
  showNonThemeTabs = false,
  showBranchesTab = false,
}) => {
  const auth = useAuth();
  const { language, setLanguage, t } = useLanguage();
  const user = auth?.user ?? null;
  const currentCompany = auth?.currentCompany ?? null;
  const companyWideRoles = currentCompany?.company_wide_roles ?? [];
  const isMainCompanyAccountant = Boolean(
    user && currentCompany?.id && companyWideRoles.includes('accountant')
  );

  const [activeTab, setActiveTab] = useState<SettingsTabType>(initialTab);
  const [jsonInput, setJsonInput] = useState('');
  const [showImportArea, setShowImportArea] = useState(false);
  const canShowBranchesTab = showNonThemeTabs || showBranchesTab;
  const visibleTab =
    activeTab === 'garages-branches' && canShowBranchesTab
      ? 'garages-branches'
      : activeTab === 'modules' && canShowBranchesTab
      ? 'modules'
      : activeTab === 'users-access' && isMainCompanyAccountant
      ? 'users-access'
      : showNonThemeTabs
      ? activeTab
      : 'theme-appearance';

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab]);

  const handleExportJson = () => {
    const jsonStr = JSON.stringify(data, null, 2);
    const blob = new Blob([jsonStr], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `virms-snapshot-${istDateString()}.json`;
    a.click();
    URL.revokeObjectURL(url);
    onSuccessMessage('VIRMS snapshot downloaded successfully.');
  };

  const handleResetSeed = () => {
    if (window.confirm('Reset all demo data back to clean canonical seed? Any uncommitted changes will be replaced.')) {
      onUpdateData(() => initialData);
      onSuccessMessage('Demo session reset to initial seed state.');
    }
  };

  const handleImportJson = () => {
    try {
      const parsed = JSON.parse(jsonInput);
      if (!parsed.garages || !parsed.vehicles || !parsed.jobs) {
        throw new Error('Invalid VIRMS snapshot format. Missing core entities.');
      }
      onUpdateData(() => parsed);
      setShowImportArea(false);
      setJsonInput('');
      onSuccessMessage('Snapshot imported successfully.');
    } catch (err: any) {
      alert('Import failed: ' + err.message);
    }
  };


  const themesList = Object.values(THEME_REGISTRY);

  return (
    <div className="space-y-4 sm:space-y-5 animate-in fade-in duration-150">
      {/* Top Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pb-2 border-b border-[#f2ebe5] dark:border-zinc-800">
        <div>
          <div className="text-[10px] font-extrabold uppercase tracking-widest text-[var(--theme-primary)]">
            {visibleTab === 'garages-branches'
              ? 'BRANCH ADMINISTRATION'
              : visibleTab === 'modules'
              ? 'MODULE STATUS'
              : visibleTab === 'users-access'
              ? 'ACCOUNT & ACCESS CONTROL'
              : showNonThemeTabs
              ? 'SYSTEM ADMINISTRATION'
              : 'PREFERENCES'}
          </div>
          <h1 className="text-xl sm:text-2xl font-extrabold text-gray-950 dark:text-white tracking-tight mt-0.5">
            {visibleTab === 'garages-branches'
              ? 'Branches'
              : visibleTab === 'modules'
              ? 'Company Modules'
              : visibleTab === 'users-access'
              ? 'User Accounts & Access'
              : showNonThemeTabs
              ? 'Settings & Workspace Governance'
              : 'Appearance & Theme'}
          </h1>
          <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5 font-medium">
            {visibleTab === 'garages-branches'
              ? 'Manage active PostgreSQL branches for your company.'
              : visibleTab === 'modules'
              ? 'View active, disabled, and unconfigured module states for your company.'
              : visibleTab === 'users-access'
              ? 'Provision accounts, fulfill password resets, and manage company user access.'
              : showNonThemeTabs
              ? 'Manage physical workshop locations, brand themes, and session demo snapshots.'
              : 'Customize the appearance of this prototype workspace.'}
          </p>
        </div>

        {/* Tab Switcher */}
        <div className="flex items-center gap-2 flex-wrap">
          {canShowBranchesTab && <button
            onClick={() => setActiveTab('garages-branches')}
            className={`px-3.5 py-1.5 rounded-full text-xs font-bold transition cursor-pointer ${
              visibleTab === 'garages-branches'
                ? 'bg-[#18181b] text-white shadow-2xs'
                : 'bg-white dark:bg-zinc-800 text-gray-600 dark:text-gray-300 border border-[#e2d8ce] dark:border-zinc-700 hover:bg-gray-50'
            }`}
          >
            Garages / Branches
          </button>}
          {canShowBranchesTab && <button
            onClick={() => setActiveTab('modules')}
            className={`px-3.5 py-1.5 rounded-full text-xs font-bold transition cursor-pointer ${
              visibleTab === 'modules'
                ? 'bg-[#18181b] text-white shadow-2xs'
                : 'bg-white dark:bg-zinc-800 text-gray-600 dark:text-gray-300 border border-[#e2d8ce] dark:border-zinc-700 hover:bg-gray-50'
            }`}
          >
            Modules
          </button>}
          {isMainCompanyAccountant && <button
            onClick={() => setActiveTab('users-access')}
            className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-bold transition cursor-pointer ${
              visibleTab === 'users-access'
                ? 'bg-[#18181b] text-white shadow-2xs'
                : 'bg-white dark:bg-zinc-800 text-gray-600 dark:text-gray-300 border border-[#e2d8ce] dark:border-zinc-700 hover:bg-gray-50'
            }`}
          >
            <Users className="w-3.5 h-3.5 text-[var(--theme-primary)]" />
            <span>User Accounts & Access</span>
          </button>}
          <button
            onClick={() => setActiveTab('theme-appearance')}
            className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-bold transition cursor-pointer ${
              visibleTab === 'theme-appearance'
                ? 'bg-[#18181b] text-white shadow-2xs'
                : 'bg-white dark:bg-zinc-800 text-gray-600 dark:text-gray-300 border border-[#e2d8ce] dark:border-zinc-700 hover:bg-gray-50'
            }`}
          >
            <Palette className="w-3.5 h-3.5 text-[var(--theme-primary)]" />
            <span>Appearance & Theme</span>
          </button>
          {showNonThemeTabs && <button
            onClick={() => setActiveTab('demo-data')}
            className={`px-3.5 py-1.5 rounded-full text-xs font-bold transition cursor-pointer ${
              activeTab === 'demo-data'
                ? 'bg-[#18181b] text-white shadow-2xs'
                : 'bg-white dark:bg-zinc-800 text-gray-600 dark:text-gray-300 border border-[#e2d8ce] dark:border-zinc-700 hover:bg-gray-50'
            }`}
          >
            Demo Data & Seed
          </button>}
        </div>
      </div>

      {/* Tab: Company Modules (Module ON/OFF Status) */}
      {visibleTab === 'modules' && <SettingsModulesPanel />}

      {/* Tab: User Accounts & Access (Main Company Accountant Only) */}
      {isMainCompanyAccountant && visibleTab === 'users-access' && (
        <UsersAndAccessPanel onSuccessMessage={onSuccessMessage} />
      )}

      {/* Tab 1: Appearance & Theme (CONTROLLED INSIDE SETTINGS ONLY) */}
      {visibleTab === 'theme-appearance' && (
        <div className="space-y-4">
          {/* Language Switcher Card */}
          <div className="virms-glass-card rounded-[24px] p-5 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h3 className="text-base font-extrabold text-gray-950 dark:text-white">
                {t('settings.languageTitle')}
              </h3>
              <p className="text-xs text-gray-600 dark:text-gray-300 mt-1">
                {t('settings.languageDesc')}
              </p>
            </div>
            <div className="inline-flex rounded-full bg-gray-100/90 dark:bg-zinc-800/90 p-1 border border-[#ebe2d8] dark:border-zinc-700">
              <button
                type="button"
                onClick={() => setLanguage('en')}
                className={`px-4 py-1.5 rounded-full text-xs font-bold transition-all cursor-pointer ${
                  language === 'en'
                    ? 'bg-[#18181b] text-white dark:bg-white dark:text-black shadow-xs'
                    : 'text-gray-600 dark:text-gray-300 hover:text-gray-950 dark:hover:text-white'
                }`}
              >
                {t('settings.languageEnglish')}
              </button>
              <button
                type="button"
                onClick={() => setLanguage('ml')}
                className={`px-4 py-1.5 rounded-full text-xs font-bold transition-all cursor-pointer ${
                  language === 'ml'
                    ? 'bg-[#18181b] text-white dark:bg-white dark:text-black shadow-xs'
                    : 'text-gray-600 dark:text-gray-300 hover:text-gray-950 dark:hover:text-white'
                }`}
              >
                {t('settings.languageMalayalam')}
              </button>
            </div>
          </div>

          <div className="dashboard-card-solid rounded-[24px] p-6 space-y-4">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h3 className="text-base font-extrabold text-gray-950 dark:text-white">
                  Brand Theme & Visual Palette
                </h3>
                <p className="text-xs text-gray-600 dark:text-gray-300 mt-1 leading-relaxed max-w-2xl">
                  Select the central brand palette for the VIRMS interface. The selected theme consistently controls primary buttons, navigation indicators, active tabs, focus states, and the background wash while strictly preserving semantic status indicators (In work, In service, Completed).
                </p>
              </div>
              <div className="px-3 py-1.5 rounded-full bg-gray-50 dark:bg-zinc-800 border border-[#e2d8ce] dark:border-zinc-700 text-xs font-bold text-gray-700 dark:text-gray-300 flex items-center gap-2 shrink-0">
                <span className="w-2.5 h-2.5 rounded-full bg-[var(--theme-primary)]" />
                <span>Active: {THEME_REGISTRY[currentThemePalette]?.name || 'Orange'}</span>
              </div>
            </div>

            {/* Theme Cards Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5 pt-2">
              {themesList.map((t) => {
                const isSelected = t.id === currentThemePalette;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => onSelectThemePalette(t.id)}
                    className={`text-left p-4 rounded-[20px] transition-all cursor-pointer relative border flex flex-col justify-between min-h-[148px] ${
                      isSelected
                        ? 'bg-white dark:bg-zinc-800/90 border-[var(--theme-primary)] shadow-md ring-2 ring-[var(--theme-primary)]/20'
                        : 'bg-white/80 dark:bg-zinc-800/40 border-[#ebe2d8] dark:border-zinc-700/80 hover:border-gray-400 dark:hover:border-zinc-600'
                    }`}
                  >
                    <div>
                      {/* Top: Theme Name & Badge */}
                      <div className="flex items-center justify-between gap-2 mb-2">
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-extrabold text-gray-950 dark:text-white">
                            {t.name}
                          </span>
                          {t.isDefault && (
                            <span className="px-2 py-0.5 rounded-full text-[9px] font-black uppercase tracking-wider bg-orange-100 text-[#FF551F] dark:bg-orange-950/60 dark:text-orange-300">
                              DEFAULT
                            </span>
                          )}
                        </div>
                        {isSelected && (
                          <div className="w-5 h-5 rounded-full bg-[var(--theme-primary)] text-white flex items-center justify-center shrink-0 shadow-xs">
                            <Check className="w-3 h-3 stroke-[3]" />
                          </div>
                        )}
                      </div>

                      {/* Swatch Previews: Accent Color over Base Background Color */}
                      <div className="flex items-center gap-2 my-2.5">
                        {/* Upper Color (Primary / Accent) */}
                        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-gray-50 dark:bg-zinc-900 border border-gray-200 dark:border-zinc-700">
                          <span
                            className="w-3.5 h-3.5 rounded-full shadow-2xs"
                            style={{ backgroundColor: t.primary }}
                          />
                          <span className="text-[10px] font-mono font-bold text-gray-700 dark:text-gray-300">
                            {t.primary}
                          </span>
                        </div>

                        {/* Lower Color (Background / Base) */}
                        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-gray-50 dark:bg-zinc-900 border border-gray-200 dark:border-zinc-700">
                          <span
                            className="w-3.5 h-3.5 rounded-full border border-gray-300 dark:border-zinc-600 shadow-2xs"
                            style={{ backgroundColor: t.baseBg }}
                          />
                          <span className="text-[10px] font-mono font-bold text-gray-700 dark:text-gray-300">
                            {t.baseBg}
                          </span>
                        </div>
                      </div>

                      {/* Description */}
                      <p className="text-[11px] text-gray-500 dark:text-gray-400 font-medium leading-relaxed">
                        {t.description}
                      </p>
                    </div>

                    {/* Footer State */}
                    <div className="pt-2.5 mt-2 border-t border-gray-100 dark:border-zinc-700/60 flex items-center justify-between text-[10px] font-bold">
                      <span className={isSelected ? 'text-[var(--theme-primary)]' : 'text-gray-400'}>
                        {isSelected ? 'Currently Applied' : 'Click to apply'}
                      </span>
                      <div
                        className="w-12 h-2 rounded-full"
                        style={{
                          background: `linear-gradient(90deg, ${t.primary} 0%, ${t.baseBg} 100%)`,
                        }}
                      />
                    </div>
                  </button>
                );
              })}
            </div>

            <div className="p-3.5 rounded-xl bg-gray-50/70 dark:bg-zinc-800/40 border border-[#ebe2d8] dark:border-zinc-800 text-xs text-gray-600 dark:text-gray-400 flex items-center gap-2">
              <span className="font-bold text-gray-900 dark:text-white">Note:</span>
              <span>Theme preference is stored locally on this workstation and automatically restores on future visits. Default fallback is always Orange.</span>
            </div>
          </div>
        </div>
      )}

      {/* Tab 2: Garages / Branches */}
      {canShowBranchesTab && visibleTab === 'garages-branches' && (
        <BackendBranchesPanel
          onSuccessMessage={onSuccessMessage}
          onOpenUsersAccess={isMainCompanyAccountant ? () => setActiveTab('users-access') : undefined}
        />
      )}

      {/* Tab 3: Demo Data */}
      {showNonThemeTabs && visibleTab === 'demo-data' && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[
              { label: 'Vehicles', count: data.vehicles.length },
              { label: 'Jobs', count: data.jobs.length },
              { label: 'Investors', count: data.investors.length },
              { label: 'Batches', count: data.batches.length },
              { label: 'Expenses', count: data.expenses.length },
              { label: 'Sales', count: data.sales.length },
              { label: 'Payments', count: data.payments.length },
              { label: 'Audit Records', count: data.audit.length },
            ].map((stat, i) => (
              <div key={i} className="dashboard-card-solid rounded-[20px] p-3.5">
                <span className="text-[11px] font-medium text-gray-500 block">{stat.label}</span>
                <span className="text-xl font-bold font-mono text-gray-950 dark:text-white mt-1 block">
                  {stat.count}
                </span>
              </div>
            ))}
          </div>

          <div className="dashboard-card-solid rounded-[24px] p-6 space-y-4">
            <h3 className="text-sm font-bold text-gray-950 dark:text-white">
              Data Persistence & Reset Controls
            </h3>
            <p className="text-xs text-gray-600 dark:text-gray-300 leading-relaxed">
              Export current session data as a JSON snapshot, import a saved state, or reset to clean VIRMS seed records.
            </p>

            <div className="flex items-center gap-3 flex-wrap pt-2">
              <button
                onClick={handleExportJson}
                className="flex items-center gap-1.5 px-4 py-2 rounded-full bg-white dark:bg-zinc-800 border border-[#e2d8ce] dark:border-zinc-700 hover:bg-gray-50 text-xs font-bold text-gray-800 dark:text-gray-200 shadow-2xs transition cursor-pointer"
              >
                <Download className="w-3.5 h-3.5 text-blue-500" />
                <span>Export Snapshot (JSON)</span>
                <DemoBadge size="compact" />
              </button>

              <button
                onClick={() => setShowImportArea(!showImportArea)}
                className="flex items-center gap-1.5 px-4 py-2 rounded-full bg-white dark:bg-zinc-800 border border-[#e2d8ce] dark:border-zinc-700 hover:bg-gray-50 text-xs font-bold text-gray-800 dark:text-gray-200 shadow-2xs transition cursor-pointer"
              >
                <Upload className="w-3.5 h-3.5 text-emerald-500" />
                <span>Import Snapshot</span>
                <DemoBadge size="compact" />
              </button>

              <button
                onClick={handleResetSeed}
                className="flex items-center gap-1.5 px-4 py-2 rounded-full bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900/50 hover:bg-red-100 text-xs font-bold text-red-700 dark:text-red-300 shadow-2xs transition cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5 text-red-600" />
                <span>Reset to Seed Data</span>
                <DemoBadge size="compact" />
              </button>
            </div>

            {showImportArea && (
              <div className="pt-4 border-t border-[#f0e7df] dark:border-zinc-800 space-y-3">
                <label className="block text-xs font-bold text-gray-700 dark:text-gray-300">
                  Paste JSON Snapshot:
                </label>
                <textarea
                  rows={5}
                  value={jsonInput}
                  onChange={(e) => setJsonInput(e.target.value)}
                  placeholder="Paste JSON content here..."
                  className="w-full p-3 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-gray-50 dark:bg-zinc-800 text-xs font-mono"
                />
                <button
                  onClick={handleImportJson}
                  className="px-4 py-2 rounded-full bg-[#18181b] text-white text-xs font-bold"
                >
                  Apply Imported Data
                  <DemoBadge size="compact" />
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Self Password Change (All Authenticated Users) */}
      {user && visibleTab !== 'demo-data' && (
        <ChangeMyPasswordCard onSuccessMessage={onSuccessMessage} />
      )}
    </div>
  );
};

const MODULE_LABELS: Record<string, string> = {
  vehicle_management: 'Vehicles',
  garage: 'Garage',
  investment: 'Investment',
  accounting: 'Accounting',
  inventory: 'Inventory',
  labour: 'Labour',
};

function formatModuleLabel(code: string): string {
  return MODULE_LABELS[code] ?? code.replace(/_/g, ' ').replace(/\b\w/g, (ch) => ch.toUpperCase());
}

const SettingsModulesPanel: React.FC = () => {
  const { currentCompany } = useAuth();
  const moduleQuery = useCompanyModuleStates();
  const modules = moduleQuery.data?.modules ?? [];

  return (
    <div className="space-y-3">
      <div>
        <h3 className="text-base font-extrabold text-gray-950 dark:text-white">Company Module States</h3>
        <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
          {currentCompany?.name ? `Active module configuration for ${currentCompany.name}.` : 'Module states for the active company.'}
        </p>
      </div>
      {moduleQuery.isLoading ? (
        <div role="status" className="rounded-2xl border border-[#eee6de] bg-white p-6 text-center text-xs text-gray-500 dark:border-zinc-800 dark:bg-zinc-900">
          Loading module states…
        </div>
      ) : moduleQuery.isError ? (
        <div role="alert" className="rounded-2xl border border-red-200 bg-red-50 p-4 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-300">
          Module states could not be loaded right now.
        </div>
      ) : modules.length === 0 ? (
        <div className="rounded-2xl border border-[#eee6de] bg-white p-6 text-center text-xs text-gray-500 dark:border-zinc-800 dark:bg-zinc-900">
          No module states returned for this company.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {modules.map((mod) => {
            const isOn = mod.state === 'enabled';
            return (
              <div
                key={mod.code}
                className="flex items-center justify-between gap-2 rounded-xl border border-[#eee6de] bg-white px-3.5 py-2.5 dark:border-zinc-800 dark:bg-zinc-900"
              >
                <div className="min-w-0">
                  <div className="truncate text-xs font-extrabold text-gray-950 dark:text-white">
                    {formatModuleLabel(mod.code)}
                  </div>
                  <div className="truncate text-[10px] text-gray-400">{mod.code}</div>
                </div>
                <span
                  className={`shrink-0 rounded-full border px-2.5 py-0.5 text-[10px] font-bold uppercase ${
                    isOn
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300'
                      : 'border-gray-200 bg-gray-50 text-gray-500 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-400'
                  }`}
                >
                  {isOn ? 'ON' : mod.state === 'disabled' ? 'OFF' : mod.state}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

const BackendBranchesPanel: React.FC<{
  onSuccessMessage: (msg: string) => void;
  onOpenUsersAccess?: () => void;
}> = ({
  onSuccessMessage,
  onOpenUsersAccess,
}) => {
  const { currentCompany, user } = useAuth();
  const queryClient = useQueryClient();
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [branchName, setBranchName] = useState('');
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [branchToDelete, setBranchToDelete] = useState<{ id: string; name: string } | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const companyId = currentCompany?.id ?? null;
  const companyWideRoles = currentCompany?.company_wide_roles ?? [];
  const canCreateBranch =
    Boolean(companyId) &&
    (Boolean(user?.roles.includes('super_admin')) ||
      companyWideRoles.includes('owner') ||
      companyWideRoles.includes('accountant'));

  const isCompanyWideManager =
    companyWideRoles.includes('owner') || companyWideRoles.includes('accountant');

  const branchesQuery = useQuery({
    queryKey: ['companies', companyId, 'branches'] as const,
    queryFn: ({ signal }) =>
      isCompanyWideManager && typeof authApi.phase5Branches === 'function'
        ? authApi.phase5Branches(companyId!, 1, signal)
        : authApi.branches(companyId!, 1, signal),
    enabled: Boolean(companyId),
  });

  const createBranchMutation = useMutation({
    mutationFn: (name: string) => authApi.createBranch(companyId!, name),
    onSuccess: async (created) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['companies', companyId, 'branches'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user?.id, companyId, 'phase5', 'branches'] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.authMe }),
      ]);
      setBranchName('');
      setSubmitError(null);
      setIsAddModalOpen(false);
      onSuccessMessage(`Branch "${created.name}" created.`);
    },
    onError: (err: unknown) => {
      const msg =
        err && typeof err === 'object' && 'message' in err && typeof err.message === 'string'
          ? err.message
          : 'Could not create branch.';
      setSubmitError(msg);
    },
  });

  const deleteBranchMutation = useMutation({
    mutationFn: (target: { id: string; name: string }) => authApi.deleteBranch(companyId!, target.id),
    onSuccess: async (_data, target) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['companies', companyId, 'branches'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', user?.id, companyId, 'phase5', 'branches'] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.authMe }),
      ]);
      setBranchToDelete(null);
      setDeleteError(null);
      onSuccessMessage(`Branch "${target.name}" deleted.`);
    },
    onError: (err: unknown) => {
      const msg =
        err && typeof err === 'object' && 'message' in err && typeof err.message === 'string'
          ? err.message
          : 'Could not delete branch.';
      setDeleteError(msg);
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = branchName.trim();
    if (!trimmed) {
      setSubmitError('Branch name is required.');
      return;
    }
    setSubmitError(null);
    createBranchMutation.mutate(trimmed);
  };

  const branches = branchesQuery.data?.results ?? [];

  return (
    <div className="space-y-4">
      <div className="dashboard-card-solid rounded-[24px] overflow-hidden">
        <div className="p-4 px-5 border-b border-[#f0e7df] dark:border-zinc-800 flex items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-gray-950 dark:text-white">
              Active Branches ({currentCompany?.name ?? 'No Company Selected'})
            </h3>
            <p className="text-[11px] text-gray-500">
              PostgreSQL branches registered for this company.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {onOpenUsersAccess && (
              <button
                type="button"
                onClick={onOpenUsersAccess}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-[#e2d8ce] bg-white hover:bg-gray-50 text-xs font-bold text-gray-800 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-100 transition cursor-pointer"
              >
                <span>Manage Users &amp; Branch Access</span>
              </button>
            )}
            {canCreateBranch && (
              <button
                type="button"
                onClick={() => {
                  setBranchName('');
                  setSubmitError(null);
                  setIsAddModalOpen(true);
                }}
                className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-[#18181b] hover:bg-black text-white text-xs font-bold transition cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5 text-[var(--theme-primary)]" />
                <span>Add Branch</span>
              </button>
            )}
          </div>
        </div>

        <div className="overflow-x-auto">
          {!companyId ? (
            <div className="p-6 text-xs text-gray-500">
              Select a company to view and manage branches.
            </div>
          ) : branchesQuery.isLoading ? (
            <div className="p-6 text-xs text-gray-500">Loading branches...</div>
          ) : branchesQuery.isError ? (
            <div className="p-6 text-xs text-red-600">
              Failed to load branches for {currentCompany?.name}.
            </div>
          ) : branches.length === 0 ? (
            <div className="p-6 text-xs text-gray-500">
              No branches found for {currentCompany?.name}.
            </div>
          ) : (
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-[#f0e7df] dark:border-zinc-800 bg-gray-50/50 dark:bg-zinc-800/30">
                  <th className="py-3 px-4 text-[11px] font-bold text-gray-600 dark:text-gray-300 uppercase">
                    Branch Name
                  </th>
                  <th className="py-3 px-4 text-[11px] font-bold text-gray-600 dark:text-gray-300 uppercase">
                    Status
                  </th>
                  <th className="py-3 px-4 text-[11px] font-bold text-gray-600 dark:text-gray-300 uppercase">
                    Branch ID
                  </th>
                  {canCreateBranch && (
                    <th className="py-3 px-4 text-right text-[11px] font-bold text-gray-600 dark:text-gray-300 uppercase">
                      Action
                    </th>
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-[#f5ede5] dark:divide-zinc-800/60">
                {branches.map((branch) => (
                  <tr key={branch.id} className="hover:bg-gray-50/70 dark:hover:bg-zinc-800/40">
                    <td className="py-3 px-4 font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
                      <Building2 className="w-3.5 h-3.5 text-gray-400" />
                      <span>{branch.name}</span>
                    </td>
                    <td className="py-3 px-4">
                      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300">
                        <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                        <span>Active Branch</span>
                      </span>
                    </td>
                    <td className="py-3 px-4 font-mono text-[11px] text-gray-500">{branch.id}</td>
                    {canCreateBranch && (
                      <td className="py-3 px-4 text-right">
                        <button
                          type="button"
                          onClick={() => {
                            setDeleteError(null);
                            setBranchToDelete({ id: branch.id, name: branch.name });
                          }}
                          className="inline-flex items-center gap-1 rounded-lg border border-red-200 px-2.5 py-1 text-[11px] font-bold text-red-600 hover:bg-red-50 dark:border-red-900/50 dark:text-red-400 dark:hover:bg-red-950/40 cursor-pointer"
                        >
                          <Trash2 className="w-3 h-3" />
                          <span>Delete</span>
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {isAddModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[1px] p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Add Branch"
        >
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-[#ebe2d8] dark:border-zinc-800 shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-[#f0e7df] dark:border-zinc-800 flex items-center justify-between">
              <div>
                <h4 className="text-sm font-bold text-gray-950 dark:text-white">Add Branch</h4>
                <p className="text-[11px] text-gray-500 mt-0.5">
                  Creates a live branch in {currentCompany?.name}.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setIsAddModalOpen(false)}
                aria-label="Close Add Branch modal"
                className="p-1.5 rounded-full text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="p-5 space-y-4">
              <div>
                <label
                  htmlFor="new-branch-name"
                  className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1.5"
                >
                  Branch Name *
                </label>
                <input
                  id="new-branch-name"
                  type="text"
                  value={branchName}
                  onChange={(e) => setBranchName(e.target.value)}
                  placeholder="e.g. Kochi North"
                  maxLength={120}
                  autoFocus
                  className="w-full px-3.5 py-2.5 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
                />
              </div>

              {submitError && (
                <div className="p-2.5 rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900/50 text-xs text-red-700 dark:text-red-300">
                  {submitError}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setIsAddModalOpen(false)}
                  className="px-4 py-2 rounded-full text-xs font-bold text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={createBranchMutation.isPending}
                  className="px-4 py-2 rounded-full bg-[#18181b] hover:bg-black disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
                >
                  {createBranchMutation.isPending ? 'Saving...' : 'Create Branch'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {branchToDelete && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[1px] p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Delete Branch"
        >
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-[#ebe2d8] dark:border-zinc-800 shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-[#f0e7df] dark:border-zinc-800 flex items-center justify-between">
              <div>
                <h4 className="text-sm font-bold text-gray-950 dark:text-white">Delete Branch</h4>
                <p className="text-[11px] text-gray-500 mt-0.5">
                  Permanently removes this unused branch from PostgreSQL.
                </p>
              </div>
              <button
                type="button"
                disabled={deleteBranchMutation.isPending}
                onClick={() => setBranchToDelete(null)}
                aria-label="Close Delete Branch modal"
                className="p-1.5 rounded-full text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 space-y-4">
              <p className="text-xs text-gray-700 dark:text-gray-300">
                Are you sure you want to delete <strong className="text-gray-950 dark:text-white">{branchToDelete.name}</strong>? Branches with linked vehicles, jobs, or accounting records are protected and cannot be deleted.
              </p>
              {deleteError && (
                <div role="alert" className="p-2.5 rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900/50 text-xs text-red-700 dark:text-red-300">
                  {deleteError}
                </div>
              )}
              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  disabled={deleteBranchMutation.isPending}
                  onClick={() => setBranchToDelete(null)}
                  className="px-4 py-2 rounded-full text-xs font-bold text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={deleteBranchMutation.isPending}
                  onClick={() => deleteBranchMutation.mutate(branchToDelete)}
                  className="px-4 py-2 rounded-full bg-red-600 hover:bg-red-700 disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
                >
                  {deleteBranchMutation.isPending ? 'Deleting...' : 'Delete Branch'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

function settingsErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    const fieldMessages = Object.values(err.fieldErrors).flat();
    return fieldMessages[0] || err.message || fallback;
  }
  if (err && typeof err === 'object' && 'message' in err && typeof err.message === 'string') {
    return err.message;
  }
  return fallback;
}

function formatAccountRoles(account: CompanyAccountSummary): string {
  const labels: string[] = [];
  for (const role of account.roles) {
    if (role === 'accountant') {
      if (account.company_wide_roles.includes('accountant')) {
        labels.push('Main Accountant');
      } else {
        labels.push('Branch Accountant');
      }
    } else if (role === 'owner') {
      labels.push('Owner');
    } else if (role === 'investor') {
      labels.push('Investor');
    } else if (role === 'media') {
      labels.push('Media');
    } else {
      labels.push(role);
    }
  }
  return labels.join(', ') || '—';
}

function formatAccountBranches(account: CompanyAccountSummary): string {
  if (account.branches.length > 0) {
    return account.branches.map((branch) => branch.name).join(', ');
  }
  if (account.company_wide_roles.length > 0) {
    return 'Company-wide';
  }
  return '—';
}

const ChangeMyPasswordCard: React.FC<{ onSuccessMessage: (msg: string) => void }> = ({
  onSuccessMessage,
}) => {
  const queryClient = useQueryClient();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [successText, setSuccessText] = useState<string | null>(null);

  const changePasswordMutation = useMutation({
    mutationFn: () =>
      authApi.changePassword(currentPassword, newPassword, confirmPassword),
    onSuccess: async () => {
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setError(null);
      setSuccessText('Your password has been updated.');
      await queryClient.invalidateQueries({ queryKey: queryKeys.authMe });
      onSuccessMessage('Password updated successfully.');
    },
    onError: (err: unknown) => {
      setSuccessText(null);
      setError(settingsErrorMessage(err, 'Could not change password.'));
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (changePasswordMutation.isPending) return;
    setError(null);
    setSuccessText(null);
    if (!currentPassword || !newPassword || !confirmPassword) {
      setError('All password fields are required.');
      return;
    }
    if (Array.from(newPassword).length < 6) {
      setError('New password must contain at least 6 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('The new passwords do not match.');
      return;
    }
    if (newPassword === currentPassword) {
      setError('Choose a different new password.');
      return;
    }
    changePasswordMutation.mutate();
  };

  return (
    <section
      aria-label="Change My Password"
      className="dashboard-card-solid rounded-[24px] p-5 sm:p-6 space-y-4"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-orange-50 text-[var(--theme-primary)] dark:bg-orange-950/40">
            <KeyRound className="w-4 h-4" />
          </span>
          <div>
            <h3 className="text-sm font-extrabold text-gray-950 dark:text-white">
              Change My Password
            </h3>
            <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
              Update your own login password. Must be at least 6 characters.
            </p>
          </div>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="grid grid-cols-1 md:grid-cols-3 gap-3.5" noValidate>
        <div>
          <label
            htmlFor="settings-current-password"
            className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1.5"
          >
            Current Password
          </label>
          <input
            id="settings-current-password"
            type="password"
            autoComplete="current-password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            className="w-full px-3.5 py-2 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
          />
        </div>
        <div>
          <label
            htmlFor="settings-new-password"
            className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1.5"
          >
            New Password
          </label>
          <input
            id="settings-new-password"
            type="password"
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            className="w-full px-3.5 py-2 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
          />
        </div>
        <div>
          <label
            htmlFor="settings-confirm-password"
            className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1.5"
          >
            Confirm New Password
          </label>
          <input
            id="settings-confirm-password"
            type="password"
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            className="w-full px-3.5 py-2 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
          />
        </div>

        <div className="md:col-span-3 flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="min-h-[1.25rem]">
            {error && (
              <p role="alert" className="text-xs font-medium text-red-600 dark:text-red-400">
                {error}
              </p>
            )}
            {successText && (
              <p role="status" className="text-xs font-medium text-emerald-700 dark:text-emerald-400">
                {successText}
              </p>
            )}
          </div>
          <button
            type="submit"
            disabled={
              changePasswordMutation.isPending ||
              !currentPassword ||
              !newPassword ||
              !confirmPassword
            }
            className="px-4 py-2 rounded-full bg-[#18181b] hover:bg-black disabled:opacity-60 text-white text-xs font-bold transition cursor-pointer"
          >
            {changePasswordMutation.isPending ? 'Updating…' : 'Update Password'}
          </button>
        </div>
      </form>
    </section>
  );
};

type LifecycleModalState =
  | { kind: 'reset'; userId: string; loginId: string; defaultReason: string }
  | { kind: 'status'; userId: string; loginId: string; nextActive: boolean }
  | { kind: 'revoke'; userId: string; loginId: string };

type TempPasswordModalState = {
  title: string;
  loginId: string;
  temporaryPassword: string;
};

const UsersAndAccessPanel: React.FC<{ onSuccessMessage: (msg: string) => void }> = ({
  onSuccessMessage,
}) => {
  const { currentCompany, user } = useAuth();
  const queryClient = useQueryClient();
  const companyId = currentCompany?.id ?? '';
  const userId = user?.id ?? '';

  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [role, setRole] = useState<'investor' | 'accountant' | 'owner' | 'media'>('investor');
  const [branchId, setBranchId] = useState('');
  const [loginId, setLoginId] = useState('');
  const [email, setEmail] = useState('');
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [createError, setCreateError] = useState<string | null>(null);

  const [lifecycleModal, setLifecycleModal] = useState<LifecycleModalState | null>(null);
  const [reasonInput, setReasonInput] = useState('');
  const [lifecycleError, setLifecycleError] = useState<string | null>(null);

  const [tempPasswordModal, setTempPasswordModal] = useState<TempPasswordModalState | null>(null);
  const [copiedPassword, setCopiedPassword] = useState(false);

  const accountsQuery = useQuery({
    queryKey: queryKeys.companyAccounts(userId, companyId),
    queryFn: ({ signal }) => authApi.listCompanyAccounts(signal),
    enabled: Boolean(userId && companyId),
  });

  const resetRequestsQuery = useQuery({
    queryKey: queryKeys.passwordResetRequests(userId, companyId),
    queryFn: ({ signal }) => authApi.listPasswordResetRequests(signal),
    enabled: Boolean(userId && companyId),
  });

  const branchesQuery = useQuery({
    queryKey: ['companies', companyId, 'branches'] as const,
    queryFn: ({ signal }) => authApi.phase5Branches(companyId, 1, signal),
    enabled: Boolean(companyId),
  });

  const invalidateAccountQueries = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.companyAccounts(userId, companyId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.passwordResetRequests(userId, companyId) }),
    ]);
  };

  const provisionMutation = useMutation({
    mutationFn: (payload: ProvisionAccountInput) => authApi.provisionAccount(payload),
    onSuccess: async (res, payload) => {
      await invalidateAccountQueries();
      setIsCreateOpen(false);
      setLoginId('');
      setEmail('');
      setFirstName('');
      setLastName('');
      setBranchId('');
      setCreateError(null);
      setCopiedPassword(false);
      setTempPasswordModal({
        title: 'Account Created',
        loginId: payload.login_id,
        temporaryPassword: res.temporary_password,
      });
      onSuccessMessage(`Account "${payload.login_id}" created.`);
    },
    onError: (err: unknown) => {
      setCreateError(settingsErrorMessage(err, 'Could not create account.'));
    },
  });

  const resetPasswordMutation = useMutation({
    mutationFn: ({ targetUserId, reason }: { targetUserId: string; reason: string; targetLoginId: string }) =>
      authApi.resetAccountPassword(targetUserId, reason),
    onSuccess: async (res, variables) => {
      await invalidateAccountQueries();
      setLifecycleModal(null);
      setReasonInput('');
      setLifecycleError(null);
      setCopiedPassword(false);
      setTempPasswordModal({
        title: 'Password Reset',
        loginId: variables.targetLoginId,
        temporaryPassword: res.temporary_password,
      });
      onSuccessMessage(`Password reset for "${variables.targetLoginId}".`);
    },
    onError: (err: unknown) => {
      setLifecycleError(settingsErrorMessage(err, 'Could not reset password.'));
    },
  });

  const setStatusMutation = useMutation({
    mutationFn: ({
      targetUserId,
      isActive,
      reason,
    }: {
      targetUserId: string;
      isActive: boolean;
      reason: string;
      targetLoginId: string;
    }) => authApi.setAccountStatus(targetUserId, isActive, reason),
    onSuccess: async (res, variables) => {
      await invalidateAccountQueries();
      setLifecycleModal(null);
      setReasonInput('');
      setLifecycleError(null);
      onSuccessMessage(
        res.is_active
          ? `Account "${variables.targetLoginId}" activated. Reset password before sign-in.`
          : `Account "${variables.targetLoginId}" deactivated.`
      );
    },
    onError: (err: unknown) => {
      setLifecycleError(settingsErrorMessage(err, 'Could not update account status.'));
    },
  });

  const revokeMutation = useMutation({
    mutationFn: ({ targetUserId, reason }: { targetUserId: string; reason: string; targetLoginId: string }) =>
      authApi.revokeAccountSessions(targetUserId, reason),
    onSuccess: async (_res, variables) => {
      await invalidateAccountQueries();
      setLifecycleModal(null);
      setReasonInput('');
      setLifecycleError(null);
      onSuccessMessage(`Sessions revoked for "${variables.targetLoginId}".`);
    },
    onError: (err: unknown) => {
      setLifecycleError(settingsErrorMessage(err, 'Could not revoke sessions.'));
    },
  });

  const dismissMutation = useMutation({
    mutationFn: (requestId: string) => authApi.dismissPasswordResetRequest(requestId),
    onSuccess: async () => {
      await invalidateAccountQueries();
      onSuccessMessage('Reset request dismissed.');
    },
  });

  const openReasonModal = (state: LifecycleModalState) => {
    setLifecycleError(null);
    setReasonInput(state.kind === 'reset' ? state.defaultReason : '');
    setLifecycleModal(state);
  };

  const handleCreateSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedLogin = loginId.trim();
    const trimmedEmail = email.trim();
    if (!trimmedLogin || !trimmedEmail) {
      setCreateError('Login ID and Email are required.');
      return;
    }
    if (role === 'accountant' && !branchId) {
      setCreateError('Select a Branch for a Branch Accountant.');
      return;
    }
    setCreateError(null);
    provisionMutation.mutate({
      tenant_id: companyId,
      role,
      branch_id: role === 'accountant' ? branchId : null,
      login_id: trimmedLogin,
      email: trimmedEmail,
      first_name: firstName.trim(),
      last_name: lastName.trim(),
    });
  };

  const handleLifecycleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!lifecycleModal) return;
    const trimmedReason = reasonInput.trim();
    if (!trimmedReason || trimmedReason.length > 500) {
      setLifecycleError('A reason of 1-500 characters is required.');
      return;
    }
    setLifecycleError(null);
    if (lifecycleModal.kind === 'reset') {
      resetPasswordMutation.mutate({
        targetUserId: lifecycleModal.userId,
        targetLoginId: lifecycleModal.loginId,
        reason: trimmedReason,
      });
    } else if (lifecycleModal.kind === 'status') {
      setStatusMutation.mutate({
        targetUserId: lifecycleModal.userId,
        targetLoginId: lifecycleModal.loginId,
        isActive: lifecycleModal.nextActive,
        reason: trimmedReason,
      });
    } else {
      revokeMutation.mutate({
        targetUserId: lifecycleModal.userId,
        targetLoginId: lifecycleModal.loginId,
        reason: trimmedReason,
      });
    }
  };

  const handleCopyTempPassword = async () => {
    if (!tempPasswordModal) return;
    try {
      await navigator.clipboard?.writeText(tempPasswordModal.temporaryPassword);
      setCopiedPassword(true);
    } catch {
      setCopiedPassword(false);
    }
  };

  const accounts = accountsQuery.data?.results ?? [];
  const pendingRequests = resetRequestsQuery.data?.results ?? [];
  const branches = branchesQuery.data?.results ?? [];
  const isLifecyclePending =
    resetPasswordMutation.isPending || setStatusMutation.isPending || revokeMutation.isPending;

  return (
    <div className="space-y-4">
      {/* (a) Pending Reset Requests Alert List */}
      {resetRequestsQuery.isError ? (
        <div
          role="alert"
          className="rounded-2xl border border-red-200 bg-red-50 p-4 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-300"
        >
          Pending password reset requests could not be loaded.
        </div>
      ) : (
        pendingRequests.length > 0 && (
          <section
            aria-label="Pending Password Reset Requests"
            className="rounded-2xl border border-amber-200 bg-amber-50/80 p-4 dark:border-amber-900/60 dark:bg-amber-950/30 space-y-3"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldAlert className="w-4 h-4 text-amber-600 dark:text-amber-400" />
                <h3 className="text-xs font-extrabold uppercase tracking-wider text-amber-900 dark:text-amber-200">
                  Pending Reset Requests ({pendingRequests.length})
                </h3>
              </div>
              <span className="text-[11px] text-amber-800/80 dark:text-amber-300/80">
                Verify identity out-of-band before issuing a temporary password.
              </span>
            </div>

            <ul className="space-y-2">
              {pendingRequests.map((req) => (
                <li
                  key={req.id}
                  className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 rounded-xl border border-amber-200/80 bg-white px-3.5 py-2.5 dark:border-amber-900/40 dark:bg-zinc-900"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-bold text-gray-950 dark:text-white">
                        {req.login_id}
                      </span>
                      <span className="text-[11px] text-gray-500">{req.email}</span>
                    </div>
                    {req.note && (
                      <p className="text-[11px] text-gray-600 dark:text-gray-300">
                        Note: {req.note}
                      </p>
                    )}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() =>
                        openReasonModal({
                          kind: 'reset',
                          userId: req.user_id,
                          loginId: req.login_id,
                          defaultReason: 'Fulfilled user password reset request',
                        })
                      }
                      className="px-3 py-1.5 rounded-lg bg-[#18181b] hover:bg-black text-white text-[11px] font-bold cursor-pointer"
                    >
                      Reset Password
                    </button>
                    <button
                      type="button"
                      disabled={dismissMutation.isPending}
                      onClick={() => dismissMutation.mutate(req.id)}
                      className="px-3 py-1.5 rounded-lg border border-gray-300 bg-white hover:bg-gray-50 disabled:opacity-60 text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 text-[11px] font-bold cursor-pointer"
                    >
                      Dismiss
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )
      )}

      {/* (b) Company Users Table */}
      <LockedTableShell
        heightClassName="h-[clamp(280px,calc(100dvh-340px),560px)]"
        header={
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-bold text-gray-950 dark:text-white">
                Company Users ({currentCompany?.name ?? 'Company'})
              </h3>
              <p className="text-[11px] text-gray-500">
                Manage Investors, Media users, Owners, and Branch Accountants. Your own account and other Main Company Accountants are protected.
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setCreateError(null);
                setRole('investor');
                setBranchId('');
                setLoginId('');
                setEmail('');
                setFirstName('');
                setLastName('');
                setIsCreateOpen(true);
              }}
              className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-[#18181b] hover:bg-black text-white text-xs font-bold transition cursor-pointer"
            >
              <UserPlus className="w-3.5 h-3.5 text-[var(--theme-primary)]" />
              <span>+ Create Account</span>
            </button>
          </div>
        }
      >
        {accountsQuery.isLoading ? (
          <div role="status" className="p-6 text-xs text-gray-500">
            Loading company accounts…
          </div>
        ) : accountsQuery.isError ? (
          <div role="alert" className="p-6 text-xs text-red-600">
            Could not load company accounts.
          </div>
        ) : accounts.length === 0 ? (
          <div className="p-6 text-xs text-gray-500">
            No company users found.
          </div>
        ) : (
          <table className="w-full text-left text-xs border-collapse">
            <thead className={LOCKED_TABLE_THEAD_CLASS}>
              <tr>
                <th className="py-2.5 px-4">Login ID</th>
                <th className="py-2.5 px-4">Email</th>
                <th className="py-2.5 px-4">Role</th>
                <th className="py-2.5 px-4">Branch</th>
                <th className="py-2.5 px-4">Status</th>
                <th className="py-2.5 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className={LOCKED_TABLE_TBODY_CLASS}>
              {accounts.map((account) => {
                const isSelf = account.id === userId;
                const isOtherCompanyAccountant =
                  !isSelf && account.company_wide_roles.includes('accountant');
                const actionsDisabled = isSelf || isOtherCompanyAccountant;
                const disabledReason = isSelf
                  ? 'You cannot modify your own account here.'
                  : isOtherCompanyAccountant
                  ? 'Main Company Accountants are managed by Platform Back Office.'
                  : undefined;

                return (
                  <tr
                    key={account.id}
                    className="hover:bg-gray-50/70 dark:hover:bg-zinc-800/40"
                  >
                    <td className="py-2.5 px-4">
                      <div className="flex items-center gap-1.5 font-bold text-gray-900 dark:text-gray-100">
                        <span>{account.login_id}</span>
                        {isSelf && (
                          <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-bold text-gray-600 dark:bg-zinc-800 dark:text-gray-300">
                            You
                          </span>
                        )}
                      </div>
                      {(account.first_name || account.last_name) && (
                        <div className="text-[11px] text-gray-500">
                          {[account.first_name, account.last_name].filter(Boolean).join(' ')}
                        </div>
                      )}
                    </td>
                    <td className="py-2.5 px-4 text-gray-700 dark:text-gray-300">
                      {account.email}
                    </td>
                    <td className="py-2.5 px-4 font-semibold text-gray-800 dark:text-gray-200">
                      {formatAccountRoles(account)}
                    </td>
                    <td className="py-2.5 px-4 text-gray-600 dark:text-gray-300">
                      {formatAccountBranches(account)}
                    </td>
                    <td className="py-2.5 px-4">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                            account.is_active
                              ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300'
                              : 'bg-gray-100 text-gray-600 dark:bg-zinc-800 dark:text-zinc-400'
                          }`}
                        >
                          <span
                            className={`w-1.5 h-1.5 rounded-full ${
                              account.is_active ? 'bg-emerald-500' : 'bg-gray-400'
                            }`}
                          />
                          <span>{account.is_active ? 'Active' : 'Inactive'}</span>
                        </span>
                        {account.must_change_password && (
                          <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-700 dark:bg-amber-950/40 dark:text-amber-300">
                            Temp password
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="py-2.5 px-4 text-right">
                      <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                        <button
                          type="button"
                          disabled={actionsDisabled}
                          title={disabledReason}
                          onClick={() =>
                            openReasonModal({
                              kind: 'reset',
                              userId: account.id,
                              loginId: account.login_id,
                              defaultReason: '',
                            })
                          }
                          className="rounded-lg border border-gray-200 px-2.5 py-1 text-[11px] font-bold text-gray-800 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-45 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                        >
                          Reset Password
                        </button>
                        <button
                          type="button"
                          disabled={actionsDisabled}
                          title={disabledReason}
                          onClick={() =>
                            openReasonModal({
                              kind: 'status',
                              userId: account.id,
                              loginId: account.login_id,
                              nextActive: !account.is_active,
                            })
                          }
                          className={`rounded-lg border px-2.5 py-1 text-[11px] font-bold disabled:cursor-not-allowed disabled:opacity-45 cursor-pointer ${
                            account.is_active
                              ? 'border-red-200 text-red-600 hover:bg-red-50 dark:border-red-900/50 dark:text-red-400 dark:hover:bg-red-950/40'
                              : 'border-emerald-200 text-emerald-700 hover:bg-emerald-50 dark:border-emerald-900/50 dark:text-emerald-300 dark:hover:bg-emerald-950/40'
                          }`}
                        >
                          {account.is_active ? 'Deactivate' : 'Activate'}
                        </button>
                        <button
                          type="button"
                          disabled={actionsDisabled}
                          title={disabledReason}
                          onClick={() =>
                            openReasonModal({
                              kind: 'revoke',
                              userId: account.id,
                              loginId: account.login_id,
                            })
                          }
                          className="rounded-lg border border-gray-200 px-2.5 py-1 text-[11px] font-bold text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-45 dark:border-zinc-700 dark:text-gray-300 dark:hover:bg-zinc-800 cursor-pointer"
                        >
                          Revoke Sessions
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </LockedTableShell>

      {/* (c) + Create Account Modal */}
      {isCreateOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[1px] p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Create Account"
        >
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-[#ebe2d8] dark:border-zinc-800 shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-[#f0e7df] dark:border-zinc-800 flex items-center justify-between">
              <div>
                <h4 className="text-sm font-bold text-gray-950 dark:text-white">Create Account</h4>
                <p className="text-[11px] text-gray-500 mt-0.5">
                  Provisions a new user in {currentCompany?.name} with a one-time temporary password.
                </p>
              </div>
              <button
                type="button"
                disabled={provisionMutation.isPending}
                onClick={() => setIsCreateOpen(false)}
                aria-label="Close Create Account modal"
                className="p-1.5 rounded-full text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleCreateSubmit} className="p-5 space-y-3.5">
              <div>
                <label
                  htmlFor="create-account-role"
                  className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1"
                >
                  Role *
                </label>
                <select
                  id="create-account-role"
                  value={role}
                  onChange={(e) => {
                    const nextRole = e.target.value as 'investor' | 'accountant' | 'owner' | 'media';
                    setRole(nextRole);
                    if (nextRole !== 'accountant') setBranchId('');
                  }}
                  className="w-full px-3 py-2 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
                >
                  <option value="investor">Investor</option>
                  <option value="accountant">Branch Accountant (Branch-Scoped)</option>
                  <option value="owner">Owner</option>
                  <option value="media">Media</option>
                </select>
              </div>

              {role === 'accountant' && (
                <div>
                  <label
                    htmlFor="create-account-branch"
                    className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1"
                  >
                    Branch *
                  </label>
                  <select
                    id="create-account-branch"
                    value={branchId}
                    onChange={(e) => setBranchId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
                  >
                    <option value="">Select a branch…</option>
                    {branches.map((branch) => (
                      <option key={branch.id} value={branch.id}>
                        {branch.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div>
                <label
                  htmlFor="create-account-login-id"
                  className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1"
                >
                  Login ID *
                </label>
                <input
                  id="create-account-login-id"
                  type="text"
                  maxLength={150}
                  value={loginId}
                  onChange={(e) => setLoginId(e.target.value)}
                  placeholder="e.g. kochi-investor-1"
                  className="w-full px-3 py-2 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
                />
              </div>

              <div>
                <label
                  htmlFor="create-account-email"
                  className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1"
                >
                  Email *
                </label>
                <input
                  id="create-account-email"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="user@company.com"
                  className="w-full px-3 py-2 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label
                    htmlFor="create-account-first-name"
                    className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1"
                  >
                    First Name
                  </label>
                  <input
                    id="create-account-first-name"
                    type="text"
                    maxLength={30}
                    value={firstName}
                    onChange={(e) => setFirstName(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
                  />
                </div>
                <div>
                  <label
                    htmlFor="create-account-last-name"
                    className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1"
                  >
                    Last Name
                  </label>
                  <input
                    id="create-account-last-name"
                    type="text"
                    maxLength={30}
                    value={lastName}
                    onChange={(e) => setLastName(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
                  />
                </div>
              </div>

              {createError && (
                <div
                  role="alert"
                  className="p-2.5 rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900/50 text-xs text-red-700 dark:text-red-300"
                >
                  {createError}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  disabled={provisionMutation.isPending}
                  onClick={() => setIsCreateOpen(false)}
                  className="px-4 py-2 rounded-full text-xs font-bold text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={provisionMutation.isPending}
                  className="px-4 py-2 rounded-full bg-[#18181b] hover:bg-black disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
                >
                  {provisionMutation.isPending ? 'Creating…' : 'Create Account'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Reason Prompt Modal for Reset / Activate / Deactivate / Revoke */}
      {lifecycleModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[1px] p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Confirm Account Action"
        >
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-[#ebe2d8] dark:border-zinc-800 shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-[#f0e7df] dark:border-zinc-800 flex items-center justify-between">
              <div>
                <h4 className="text-sm font-bold text-gray-950 dark:text-white">
                  {lifecycleModal.kind === 'reset'
                    ? `Reset Password — ${lifecycleModal.loginId}`
                    : lifecycleModal.kind === 'status'
                    ? `${lifecycleModal.nextActive ? 'Activate' : 'Deactivate'} — ${lifecycleModal.loginId}`
                    : `Revoke Sessions — ${lifecycleModal.loginId}`}
                </h4>
                <p className="text-[11px] text-gray-500 mt-0.5">
                  Enter an audit reason (1–500 characters). Never include passwords or secrets.
                </p>
              </div>
              <button
                type="button"
                disabled={isLifecyclePending}
                onClick={() => setLifecycleModal(null)}
                aria-label="Close action modal"
                className="p-1.5 rounded-full text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleLifecycleSubmit} className="p-5 space-y-4">
              <div>
                <label
                  htmlFor="lifecycle-reason"
                  className="block text-xs font-bold text-gray-700 dark:text-gray-300 mb-1.5"
                >
                  Reason *
                </label>
                <input
                  id="lifecycle-reason"
                  type="text"
                  maxLength={500}
                  value={reasonInput}
                  onChange={(e) => setReasonInput(e.target.value)}
                  placeholder="e.g. Verified user support request"
                  autoFocus
                  className="w-full px-3.5 py-2.5 rounded-xl border border-[#e2d8ce] dark:border-zinc-700 bg-white dark:bg-zinc-800 text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]"
                />
              </div>

              {lifecycleError && (
                <div
                  role="alert"
                  className="p-2.5 rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900/50 text-xs text-red-700 dark:text-red-300"
                >
                  {lifecycleError}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  disabled={isLifecyclePending}
                  onClick={() => setLifecycleModal(null)}
                  className="px-4 py-2 rounded-full text-xs font-bold text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isLifecyclePending}
                  className="px-4 py-2 rounded-full bg-[#18181b] hover:bg-black disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
                >
                  {isLifecyclePending
                    ? 'Processing…'
                    : lifecycleModal.kind === 'reset'
                    ? 'Confirm Reset'
                    : lifecycleModal.kind === 'status'
                    ? lifecycleModal.nextActive
                      ? 'Confirm Activate'
                      : 'Confirm Deactivate'
                    : 'Confirm Revoke'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* (d) One-Time Temporary Password Copy Modal */}
      {tempPasswordModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[1px] p-4"
          role="dialog"
          aria-modal="true"
          aria-label="One-Time Temporary Password"
        >
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-[#ebe2d8] dark:border-zinc-800 shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-[#f0e7df] dark:border-zinc-800 flex items-center justify-between">
              <div>
                <h4 className="text-sm font-bold text-gray-950 dark:text-white">
                  {tempPasswordModal.title}
                </h4>
                <p className="text-[11px] text-gray-500 mt-0.5">
                  Login ID: <strong className="text-gray-800 dark:text-gray-200">{tempPasswordModal.loginId}</strong>
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setCopiedPassword(false);
                  setTempPasswordModal(null);
                }}
                aria-label="Close Temporary Password modal"
                className="p-1.5 rounded-full text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
                <strong>Shown only once:</strong> Copy and share this temporary password securely now. It cannot be viewed again, and the user must change it on first sign-in.
              </div>

              <div className="flex items-center justify-between gap-2 rounded-xl border border-[#e2d8ce] bg-gray-50 px-3.5 py-2.5 dark:border-zinc-700 dark:bg-zinc-800">
                <code className="text-xs font-mono font-bold text-gray-950 dark:text-white break-all select-all">
                  {tempPasswordModal.temporaryPassword}
                </code>
                <button
                  type="button"
                  onClick={handleCopyTempPassword}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[#18181b] hover:bg-black px-3 py-1.5 text-[11px] font-bold text-white cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" />
                  <span>{copiedPassword ? 'Copied!' : 'Copy'}</span>
                </button>
              </div>

              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => {
                    setCopiedPassword(false);
                    setTempPasswordModal(null);
                  }}
                  className="px-4 py-2 rounded-full bg-[#18181b] hover:bg-black text-white text-xs font-bold cursor-pointer"
                >
                  Done
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
