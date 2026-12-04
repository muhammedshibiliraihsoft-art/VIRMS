import React, { useEffect, useState } from 'react';
import { Check, Download, PlusSquare, Share, Sparkles, X } from 'lucide-react';
import {
  clearDeferredInstallPrompt,
  getDeferredInstallPrompt,
  initBeforeInstallPromptCapture,
  subscribeDeferredInstallPrompt,
  type BeforeInstallPromptEvent,
} from '../../pwa/installPromptStore';
import {
  dismissAppUpdate,
  dismissInstallPrompt,
  evaluateAppUpdateStatus,
  getAppVersion,
  isInstallPromptDismissed,
  isIosSafariBrowser,
  isStandaloneApp,
} from '../../pwa/pwaState';

export const PwaUpdatePopup: React.FC<{ onDismissed?: () => void }> = ({ onDismissed }) => {
  const [visible, setVisible] = useState<boolean>(() => evaluateAppUpdateStatus());
  const version = getAppVersion();

  const handleDismiss = () => {
    dismissAppUpdate(version);
    setVisible(false);
    onDismissed?.();
  };

  if (!visible) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Your app is updated"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4 backdrop-blur-sm"
    >
      <div className="virms-glass-card relative w-full max-w-xs rounded-2xl p-6 text-center shadow-2xl ring-1 ring-[var(--theme-primary-border)]">
        <button
          type="button"
          onClick={handleDismiss}
          aria-label="Dismiss app update notice"
          className="absolute right-3 top-3 rounded-lg p-1 text-gray-400 hover:bg-black/5 hover:text-gray-700 dark:hover:bg-white/10 dark:hover:text-gray-200 cursor-pointer"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-[var(--theme-primary-soft)] text-[var(--theme-primary)] ring-1 ring-[var(--theme-primary-border)]">
          <Sparkles className="h-7 w-7" aria-hidden="true" />
        </div>

        <h2 className="mt-4 text-sm font-extrabold text-gray-950 dark:text-white">
          Your app is updated
        </h2>
        <p className="mt-1 text-xs text-gray-600 dark:text-gray-300">
          Mullas Garage refreshed to the latest version ({version}).
        </p>

        <div className="mt-5 flex items-center justify-center">
          <button
            type="button"
            onClick={handleDismiss}
            style={{ background: 'var(--theme-accent-gradient)' }}
            className="inline-flex h-9 items-center gap-1.5 rounded-full px-5 text-xs font-bold text-white shadow-md hover:opacity-95 cursor-pointer transition"
          >
            <Check className="h-3.5 w-3.5" aria-hidden="true" />
            OK, Got it
          </button>
        </div>
      </div>
    </div>
  );
};

export const PwaInstallPrompt: React.FC<{ hidden?: boolean }> = ({ hidden = false }) => {
  const [deferredPrompt, setDeferredPrompt] = useState<BeforeInstallPromptEvent | null>(
    () => getDeferredInstallPrompt(),
  );
  const [dismissed, setDismissed] = useState<boolean>(() => isInstallPromptDismissed());
  const [standalone, setStandalone] = useState<boolean>(() => isStandaloneApp());
  const [iosSafari] = useState<boolean>(() => isIosSafariBrowser());
  const [installing, setInstalling] = useState(false);
  const [installPhase, setInstallPhase] = useState<'idle' | 'installing' | 'installed'>('idle');
  const [installProgress, setInstallProgress] = useState(0);
  const [showMobileFallback, setShowMobileFallback] = useState(false);
  const [showManualSteps, setShowManualSteps] = useState(false);

  useEffect(() => {
    const t = window.setTimeout(() => setShowMobileFallback(true), 800);
    return () => window.clearTimeout(t);
  }, []);

  useEffect(() => {
    initBeforeInstallPromptCapture();
    setDeferredPrompt(getDeferredInstallPrompt());
    setStandalone(isStandaloneApp());
    const onInstalled = () => {
      setInstallProgress(100);
      setInstallPhase('installed');
    };
    window.addEventListener('appinstalled', onInstalled);
    const unsub = subscribeDeferredInstallPrompt(() => {
      setDeferredPrompt(getDeferredInstallPrompt());
      setStandalone(isStandaloneApp());
    });
    return () => {
      window.removeEventListener('appinstalled', onInstalled);
      unsub();
    };
  }, []);

  useEffect(() => {
    if (installPhase !== 'installing') return;
    setInstallProgress(12);
    const timer = window.setInterval(() => {
      setInstallProgress((prev) => {
        if (prev >= 95) {
          window.clearInterval(timer);
          return 95;
        }
        return Math.min(95, prev + 14);
      });
    }, 220);
    const finishTimer = window.setTimeout(() => {
      setInstallProgress(100);
      setInstallPhase('installed');
    }, 1800);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(finishTimer);
    };
  }, [installPhase]);

  if (installPhase !== 'idle') {
    const isDone = installPhase === 'installed';
    return (
      <div
        role="dialog"
        aria-modal="true"
        aria-label={isDone ? 'VIRMS App Installed' : 'Installing VIRMS App'}
        className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4 backdrop-blur-sm"
      >
        <div className="virms-glass-card w-full max-w-xs rounded-2xl p-6 text-center shadow-2xl ring-1 ring-[var(--theme-primary-border)]">
          <div className="relative mx-auto flex h-20 w-20 items-center justify-center">
            {!isDone ? (
              <div
                aria-hidden="true"
                className="absolute inset-0 rounded-full border-[3px] border-[var(--theme-primary-soft)] border-t-[var(--theme-primary)] animate-spin"
              />
            ) : (
              <div
                aria-hidden="true"
                className="absolute inset-0 rounded-full border-[3px] border-emerald-500/80"
              />
            )}
            <img
              src="/icons/icon-192x192.png"
              alt="VIRMS app icon"
              className="h-14 w-14 rounded-2xl shadow-md"
            />
          </div>

          <h2 className="mt-4 text-sm font-extrabold text-gray-950 dark:text-white">
            {isDone ? 'VIRMS App Installed' : 'Installing VIRMS App…'}
          </h2>
          <p className="mt-1 text-xs text-gray-600 dark:text-gray-300">
            {isDone
              ? 'Added to your Home Screen. Open VIRMS from your Home Screen icon for full-screen app mode.'
              : `Installing workspace… ${installProgress}%`}
          </p>

          {/* Progress Bar */}
          <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-black/10 dark:bg-white/10">
            <div
              className="h-full rounded-full transition-all duration-200 ease-out"
              style={{
                width: `${installProgress}%`,
                background: isDone ? '#10b981' : 'var(--theme-accent-gradient)',
              }}
            />
          </div>

          <div className="mt-5 flex items-center justify-center">
            <button
              type="button"
              disabled={!isDone}
              onClick={() => {
                setInstallPhase('idle');
                setDismissed(true);
              }}
              style={{ background: 'var(--theme-accent-gradient)' }}
              className="inline-flex h-9 items-center gap-1.5 rounded-full px-5 text-xs font-bold text-white shadow-md hover:opacity-95 disabled:opacity-45 disabled:cursor-not-allowed cursor-pointer transition"
            >
              <Check className="h-3.5 w-3.5" aria-hidden="true" />
              {isDone ? 'Done' : 'Installing…'}
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (hidden || standalone || dismissed) return null;

  const canInstallNative = Boolean(deferredPrompt);
  const showIosGuide = !canInstallNative && iosSafari;
  const isOtherMobileBrowser =
    !canInstallNative &&
    !showIosGuide &&
    showMobileFallback &&
    typeof navigator !== 'undefined' &&
    /Android|Mobile|VivoBrowser|SamsungBrowser|MiuiBrowser|OPR|Firefox/i.test(navigator.userAgent);
  if (!canInstallNative && !showIosGuide && !isOtherMobileBrowser) return null;

  const handleDismiss = () => {
    dismissInstallPrompt();
    setDismissed(true);
  };

  const handleInstallClick = async () => {
    if (!deferredPrompt || installing) return;
    setInstalling(true);
    try {
      await deferredPrompt.prompt();
      const choice = await deferredPrompt.userChoice;
      if (choice.outcome === 'accepted') {
        clearDeferredInstallPrompt();
        setInstallPhase('installing');
        window.setTimeout(() => {
          setInstallPhase((curr) => (curr === 'installing' ? 'installed' : curr));
        }, 1600);
      } else {
        dismissInstallPrompt();
        setDismissed(true);
      }
    } finally {
      setInstalling(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Install Mullas Garage app"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4 backdrop-blur-sm"
    >
      <aside
        role="region"
        aria-label="Install Mullas Garage app"
        className="virms-glass-card relative w-full max-w-xs rounded-2xl p-6 text-center shadow-2xl ring-1 ring-[var(--theme-primary-border)]"
      >
        <button
          type="button"
          onClick={handleDismiss}
          aria-label="Dismiss install prompt"
          className="absolute right-3 top-3 rounded-lg p-1 text-gray-400 hover:bg-black/5 hover:text-gray-700 dark:hover:bg-white/10 dark:hover:text-gray-200 cursor-pointer"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-[var(--theme-primary-soft)] ring-1 ring-[var(--theme-primary-border)]">
          <img
            src="/icons/icon-192x192.png"
            alt="Mullas Garage app icon"
            className="h-12 w-12 rounded-xl shadow-sm"
          />
        </div>

        <h2 className="mt-4 text-sm font-extrabold text-gray-950 dark:text-white">
          Install Mullas Garage
        </h2>
        <p className="mt-1 text-xs text-gray-600 dark:text-gray-300">
          {canInstallNative
            ? 'Launch faster from your home screen with full-screen workspace view.'
            : showIosGuide
              ? 'Add Mullas Garage to your iPhone or iPad Home Screen via Safari.'
              : 'Add Mullas Garage to your Home Screen from your browser menu.'}
        </p>

        {canInstallNative ? (
          <div className="mt-5 flex items-center justify-center gap-2">
            <button
              type="button"
              onClick={handleDismiss}
              className="virms-glass-pill h-9 rounded-full px-4 text-xs font-bold text-gray-700 dark:text-gray-200 cursor-pointer"
            >
              Later
            </button>
            <button
              type="button"
              onClick={() => void handleInstallClick()}
              disabled={installing}
              style={{ background: 'var(--theme-accent-gradient)' }}
              className="inline-flex h-9 items-center gap-1.5 rounded-full px-4 text-xs font-bold text-white shadow-md hover:opacity-95 disabled:opacity-50 cursor-pointer"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              {installing ? 'Opening…' : 'Install App'}
            </button>
          </div>
        ) : showIosGuide ? (
          <div className="mt-4 space-y-2 text-left">
            <div className="virms-glass-subcard rounded-xl p-2.5 text-[11px] text-gray-700 dark:text-gray-200">
              <ol className="space-y-1.5">
                <li className="flex items-center gap-2">
                  <Share className="h-3.5 w-3.5 shrink-0 text-[var(--theme-primary)]" aria-hidden="true" />
                  <span>1. Tap the <strong>Share</strong> icon at the bottom of Safari.</span>
                </li>
                <li className="flex items-center gap-2">
                  <PlusSquare className="h-3.5 w-3.5 shrink-0 text-[var(--theme-primary)]" aria-hidden="true" />
                  <span>2. Tap <strong>Add to Home Screen</strong>.</span>
                </li>
                <li className="flex items-center gap-2">
                  <Check className="h-3.5 w-3.5 shrink-0 text-[var(--theme-primary)]" aria-hidden="true" />
                  <span>3. Tap <strong>Add</strong> in the top right.</span>
                </li>
              </ol>
            </div>
            <div className="flex justify-center pt-1">
              <button
                type="button"
                onClick={handleDismiss}
                className="virms-glass-pill h-8 rounded-full px-4 text-xs font-bold text-gray-700 dark:text-gray-200 cursor-pointer"
              >
                Later
              </button>
            </div>
          </div>
        ) : (
          <div className="mt-4 space-y-3">
            {showManualSteps && (
              <div className="virms-glass-subcard rounded-xl p-2.5 text-left text-[11px] text-gray-700 dark:text-gray-200">
                <ol className="space-y-1.5">
                  <li className="flex items-center gap-2">
                    <PlusSquare className="h-3.5 w-3.5 shrink-0 text-[var(--theme-primary)]" aria-hidden="true" />
                    <span>1. Open your browser menu (<strong>⋮</strong> or <strong>≡</strong>).</span>
                  </li>
                  <li className="flex items-center gap-2">
                    <Download className="h-3.5 w-3.5 shrink-0 text-[var(--theme-primary)]" aria-hidden="true" />
                    <span>2. Tap <strong>Add to Home screen</strong> or <strong>Install app</strong>.</span>
                  </li>
                </ol>
              </div>
            )}
            <div className="flex items-center justify-center gap-2">
              <button
                type="button"
                onClick={handleDismiss}
                className="virms-glass-pill h-9 rounded-full px-4 text-xs font-bold text-gray-700 dark:text-gray-200 cursor-pointer"
              >
                Later
              </button>
              <button
                type="button"
                onClick={() => {
                  if (deferredPrompt) {
                    void handleInstallClick();
                  } else {
                    setShowManualSteps(true);
                  }
                }}
                style={{ background: 'var(--theme-accent-gradient)' }}
                className="inline-flex h-9 items-center gap-1.5 rounded-full px-4 text-xs font-bold text-white shadow-md hover:opacity-95 cursor-pointer"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                Install App
              </button>
            </div>
          </div>
        )}
      </aside>
    </div>
  );
};

export const PwaPrompts: React.FC = () => {
  const [updateBlockingInstall, setUpdateBlockingInstall] = useState<boolean>(() =>
    evaluateAppUpdateStatus(),
  );

  return (
    <>
      <PwaUpdatePopup onDismissed={() => setUpdateBlockingInstall(false)} />
      <PwaInstallPrompt hidden={updateBlockingInstall} />
    </>
  );
};
