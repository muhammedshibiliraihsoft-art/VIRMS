import React, { useMemo, useState } from 'react';
import { ArrowLeft, ArrowRight, BookOpen, CheckCircle2, HelpCircle, Search, Sparkles, X } from 'lucide-react';
import {
  ACCOUNTANT_GUIDE_ITEMS,
  AccountantGuideItem,
  normalizeGuideRoute,
  searchGuideItems,
} from '../../data/accountantGuideData';

export interface AccountantAssistantProps {
  activeRoute: string;
  onNavigate?: (routeKey: string) => void;
}

export const AccountantAssistant: React.FC<AccountantAssistantProps> = ({
  activeRoute,
  onNavigate,
}) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [selectedItem, setSelectedItem] = useState<AccountantGuideItem | null>(null);
  const [filterRoute, setFilterRoute] = useState<string | null>(null);

  const normalizedRoute = normalizeGuideRoute(activeRoute);

  const currentPageItems = useMemo(
    () => ACCOUNTANT_GUIDE_ITEMS.filter((item) => item.routeKey === normalizedRoute),
    [normalizedRoute]
  );

  const dashboardCoreItems = useMemo(
    () => ACCOUNTANT_GUIDE_ITEMS.filter((item) => item.isDashboardCore),
    []
  );

  const typingMatches = useMemo(() => searchGuideItems(query), [query]);

  const filteredBrowseItems = useMemo(() => {
    if (!filterRoute) return ACCOUNTANT_GUIDE_ITEMS;
    return ACCOUNTANT_GUIDE_ITEMS.filter((item) => item.routeKey === filterRoute);
  }, [filterRoute]);

  const uniquePages = useMemo(() => {
    const seen = new Map<string, string>();
    for (const item of ACCOUNTANT_GUIDE_ITEMS) {
      if (!seen.has(item.routeKey)) seen.set(item.routeKey, item.pageLabelMl);
    }
    return Array.from(seen.entries());
  }, []);

  const handleClose = () => {
    setOpen(false);
  };

  const handleOpen = () => {
    setSelectedItem(null);
    setFilterRoute(null);
    setQuery('');
    setOpen(true);
  };

  return (
    <>
      {/* Floating Assistant Trigger Button */}
      <button
        type="button"
        onClick={handleOpen}
        aria-label="അക്കൗണ്ടന്റ് സഹായി തുറക്കുക"
        title="അക്കൗണ്ടന്റ് സഹായി (Malayalam Guide)"
        className="fixed bottom-4 right-4 z-40 inline-flex items-center gap-2 rounded-full border border-sky-200/80 bg-white/95 px-3.5 py-2 text-xs font-extrabold text-gray-900 shadow-lg backdrop-blur-md transition hover:scale-[1.03] hover:border-sky-300 hover:shadow-xl active:scale-[0.98] dark:border-sky-500/30 dark:bg-zinc-900/95 dark:text-white cursor-pointer"
      >
        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br from-sky-500 to-blue-600 text-white shadow-xs">
          <HelpCircle className="h-3.5 w-3.5" />
        </span>
        <span>സഹായി</span>
        <span className="hidden sm:inline text-[10px] font-semibold text-sky-600 dark:text-sky-400">· Guide</span>
      </button>

      {/* Assistant Modal / Drawer */}
      {open && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-end bg-black/40 p-2 backdrop-blur-[2px] sm:p-4"
          onClick={handleClose}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="അക്കൗണ്ടന്റ് സഹായി"
            onClick={(event) => event.stopPropagation()}
            className="flex max-h-[88vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-[#e2d8ce] bg-white shadow-2xl dark:border-zinc-700 dark:bg-zinc-900"
          >
            {/* Header */}
            <div className="flex items-start justify-between gap-3 border-b border-[#efe7df] bg-gradient-to-r from-sky-50/90 to-white px-4 py-3 dark:border-zinc-800 dark:from-sky-950/30 dark:to-zinc-900">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <Sparkles className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                  <span className="text-[10px] font-extrabold uppercase tracking-wider text-sky-700 dark:text-sky-300">
                    അക്കൗണ്ടന്റ് സഹായി · മലയാളം ഗൈഡ്
                  </span>
                </div>
                <h2 className="mt-0.5 truncate text-sm font-extrabold text-gray-950 dark:text-white">
                  ഇപ്പോഴുള്ള പേജ്: {activeRoute}
                </h2>
              </div>
              <button
                type="button"
                onClick={handleClose}
                aria-label="സഹായി അടയ്ക്കുക"
                className="rounded-full p-1.5 text-gray-500 hover:bg-gray-100 dark:text-gray-400 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Search / Typing Input with Instant Letter Detection */}
            <div className="border-b border-[#efe7df] bg-[#fcfaf8] px-4 py-2.5 dark:border-zinc-800 dark:bg-zinc-950/60">
              <label className="relative block">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
                <input
                  type="text"
                  value={query}
                  onChange={(event) => {
                    setQuery(event.target.value);
                    if (selectedItem) setSelectedItem(null);
                  }}
                  placeholder="എന്താണ് ചെയ്യേണ്ടത് എന്ന് ടൈപ്പ് ചെയ്യൂ... (ഉദാ: vandi, sale, date, pay)"
                  className="h-9 w-full rounded-xl border border-[#e2d8ce] bg-white pl-8 pr-8 text-xs text-gray-900 outline-none focus:border-sky-500 dark:border-zinc-700 dark:bg-zinc-900 dark:text-white"
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => setQuery('')}
                    aria-label="തിരച്ചിൽ മായ്ക്കുക"
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-gray-400 hover:text-gray-700 dark:hover:text-gray-200 cursor-pointer"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </label>

              {/* Autocomplete Suggestion Chips while typing */}
              {query.trim().length > 0 && !selectedItem && (
                <div className="mt-2">
                  <div className="mb-1 text-[10px] font-bold text-gray-500 dark:text-gray-400">
                    {typingMatches.length > 0
                      ? 'നിങ്ങൾ തിരയുന്നത് തിരഞ്ഞെടുക്കൂ (ക്ലിക്ക് ചെയ്യുക):'
                      : 'ഈ വാക്കിന് അനുയോജ്യമായ വിവരങ്ങൾ കണ്ടെത്തിയില്ല. താഴെ ലിസ്റ്റിൽ നിന്ന് തിരഞ്ഞെടുക്കാം.'}
                  </div>
                  {typingMatches.length > 0 && (
                    <div className="flex max-h-36 flex-col gap-1 overflow-y-auto">
                      {typingMatches.slice(0, 6).map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => setSelectedItem(item)}
                          className="flex items-center justify-between gap-2 rounded-lg border border-sky-200 bg-sky-50/70 px-2.5 py-1.5 text-left transition hover:bg-sky-100/80 dark:border-sky-900/60 dark:bg-sky-950/30 dark:hover:bg-sky-900/40 cursor-pointer"
                        >
                          <div className="min-w-0">
                            <div className="truncate text-xs font-bold text-gray-950 dark:text-white">{item.titleMl}</div>
                            <div className="truncate text-[10px] text-sky-700 dark:text-sky-300">{item.pageLabelMl}</div>
                          </div>
                          <ArrowRight className="h-3.5 w-3.5 shrink-0 text-sky-600 dark:text-sky-400" />
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Body */}
            <div className="flex-1 space-y-4 overflow-y-auto p-4">
              {selectedItem ? (
                /* Detailed Step-by-Step Guide */
                <div className="space-y-3">
                  <button
                    type="button"
                    onClick={() => setSelectedItem(null)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#e2d8ce] px-2.5 py-1 text-[11px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                  >
                    <ArrowLeft className="h-3 w-3" />
                    തിരികെ ലിസ്റ്റിലേക്ക്
                  </button>

                  <div className="rounded-xl border border-sky-200/80 bg-sky-50/50 p-3.5 dark:border-sky-900/50 dark:bg-sky-950/20">
                    <div className="text-[10px] font-extrabold uppercase tracking-wider text-sky-700 dark:text-sky-300">
                      {selectedItem.pageLabelMl}
                    </div>
                    <h3 className="mt-1 text-sm font-extrabold text-gray-950 dark:text-white">
                      {selectedItem.titleMl}
                    </h3>
                    <p className="mt-1 text-xs text-gray-600 dark:text-gray-300">
                      {selectedItem.summaryMl}
                    </p>
                  </div>

                  <div className="space-y-2">
                    <div className="text-xs font-extrabold text-gray-900 dark:text-white">
                      എങ്ങനെയാണ് ചെയ്യേണ്ടത്? (ഘട്ടം ഘട്ടമായി):
                    </div>
                    <ol className="space-y-2">
                      {selectedItem.stepsMl.map((step, idx) => (
                        <li
                          key={idx}
                          className="flex items-start gap-2.5 rounded-xl border border-[#efe7df] bg-[#fcfaf8] p-2.5 text-xs text-gray-800 dark:border-zinc-800 dark:bg-zinc-950/60 dark:text-gray-200"
                        >
                          <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gray-900 text-[10px] font-extrabold text-white dark:bg-white dark:text-black">
                            {idx + 1}
                          </span>
                          <span className="leading-relaxed">{step}</span>
                        </li>
                      ))}
                    </ol>
                  </div>

                  {selectedItem.noteMl && (
                    <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                      <span>{selectedItem.noteMl}</span>
                    </div>
                  )}

                  {onNavigate && normalizeGuideRoute(activeRoute) !== selectedItem.routeKey && (
                    <button
                      type="button"
                      onClick={() => {
                        onNavigate(selectedItem.routeKey);
                        setOpen(false);
                      }}
                      className="inline-flex h-9 w-full items-center justify-center gap-1.5 rounded-xl bg-gray-900 px-3 text-xs font-bold text-white hover:bg-black dark:bg-white dark:text-black cursor-pointer"
                    >
                      <span>{selectedItem.pageLabelMl} പേജിലേക്ക് പോകുക</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              ) : (
                /* Overview List: Current Page + Dashboard Key Actions + All Pages */
                <>
                  {/* 1. Current Page Actions */}
                  <div>
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <h3 className="flex items-center gap-1.5 text-xs font-extrabold text-gray-950 dark:text-white">
                        <BookOpen className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                        <span>ഈ പേജിൽ ചെയ്യാവുന്ന കാര്യങ്ങൾ ({activeRoute})</span>
                      </h3>
                    </div>
                    {currentPageItems.length > 0 ? (
                      <div className="space-y-1.5">
                        {currentPageItems.map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            onClick={() => setSelectedItem(item)}
                            className="flex w-full items-center justify-between gap-2 rounded-xl border border-[#e5ddd4] bg-white p-2.5 text-left transition hover:border-sky-300 hover:bg-sky-50/40 dark:border-zinc-800 dark:bg-zinc-950/50 dark:hover:border-sky-700 cursor-pointer"
                          >
                            <div className="min-w-0">
                              <div className="text-xs font-bold text-gray-950 dark:text-white">{item.titleMl}</div>
                              <div className="mt-0.5 line-clamp-1 text-[11px] text-gray-500 dark:text-gray-400">{item.summaryMl}</div>
                            </div>
                            <ArrowRight className="h-3.5 w-3.5 shrink-0 text-gray-400" />
                          </button>
                        ))}
                      </div>
                    ) : (
                      <div className="rounded-xl border border-dashed border-[#e2d8ce] p-3 text-xs text-gray-500 dark:border-zinc-700 dark:text-gray-400">
                        ഈ പേജിനായുള്ള പ്രധാന കാര്യങ്ങൾ താഴെ എല്ലാ പേജുകളുടെയും ലിസ്റ്റിൽ കാണാം.
                      </div>
                    )}
                  </div>

                  {/* 2. Important Dashboard & Daily Core Actions */}
                  <div>
                    <h3 className="mb-2 text-xs font-extrabold text-gray-950 dark:text-white">
                      പ്രധാനപ്പെട്ട ദൈനംദിന കാര്യങ്ങൾ (Quick Guide)
                    </h3>
                    <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                      {dashboardCoreItems.map((item) => (
                        <button
                          key={`core-${item.id}`}
                          type="button"
                          onClick={() => setSelectedItem(item)}
                          className="flex items-start justify-between gap-2 rounded-xl border border-[#e5ddd4] bg-[#fcfaf8] p-2.5 text-left transition hover:border-sky-300 hover:bg-sky-50/40 dark:border-zinc-800 dark:bg-zinc-950/40 dark:hover:border-sky-700 cursor-pointer"
                        >
                          <div className="min-w-0">
                            <div className="text-[11px] font-extrabold text-gray-900 dark:text-white">{item.titleMl}</div>
                            <div className="mt-0.5 truncate text-[10px] text-gray-500 dark:text-gray-400">{item.pageLabelMl}</div>
                          </div>
                          <ArrowRight className="mt-0.5 h-3 w-3 shrink-0 text-gray-400" />
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* 3. All Pages Browser */}
                  <div>
                    <h3 className="mb-2 text-xs font-extrabold text-gray-950 dark:text-white">
                      എല്ലാ പേജുകളിലെയും കാര്യങ്ങൾ (ആദ്യം മുതൽ അവസാനം വരെ)
                    </h3>
                    <div className="mb-2 flex flex-wrap gap-1">
                      <button
                        type="button"
                        onClick={() => setFilterRoute(null)}
                        className={`rounded-full px-2.5 py-1 text-[10px] font-bold transition cursor-pointer ${
                          filterRoute === null
                            ? 'bg-gray-900 text-white dark:bg-white dark:text-black'
                            : 'border border-[#e2d8ce] text-gray-600 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-300'
                        }`}
                      >
                        എല്ലാം ({ACCOUNTANT_GUIDE_ITEMS.length})
                      </button>
                      {uniquePages.map(([key, label]) => (
                        <button
                          key={key}
                          type="button"
                          onClick={() => setFilterRoute(key)}
                          className={`rounded-full px-2.5 py-1 text-[10px] font-bold transition cursor-pointer ${
                            filterRoute === key
                              ? 'bg-gray-900 text-white dark:bg-white dark:text-black'
                              : 'border border-[#e2d8ce] text-gray-600 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-300'
                          }`}
                        >
                          {label.split(' (')[0]}
                        </button>
                      ))}
                    </div>
                    <div className="space-y-1.5">
                      {filteredBrowseItems.map((item) => (
                        <button
                          key={`all-${item.id}`}
                          type="button"
                          onClick={() => setSelectedItem(item)}
                          className="flex w-full items-center justify-between gap-2 rounded-xl border border-[#efe7df] bg-white px-3 py-2 text-left transition hover:border-sky-300 hover:bg-sky-50/30 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-sky-700 cursor-pointer"
                        >
                          <div className="min-w-0">
                            <div className="text-[11px] font-bold text-gray-900 dark:text-white">{item.titleMl}</div>
                            <div className="truncate text-[10px] text-gray-500 dark:text-gray-400">{item.pageLabelMl}</div>
                          </div>
                          <ArrowRight className="h-3 w-3 shrink-0 text-gray-400" />
                        </button>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
};
