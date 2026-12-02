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
      aria-label="Your app is updated"
      className="fixed bottom-20 right-4 z-50 w-[min(92vw,360px)] rounded-2xl border border-orange-200 bg-white p-4 shadow-2xl dark:border-zinc-700 dark:bg-zinc-900 lg:bottom-4"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-orange-50 text-orange-600 dark:bg-orange-950/50 dark:text-orange-400">
            <Sparkles className="h-4 w-4" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">
              Your app is updated
            </h2>
            <p className="mt-0.5 text-xs text-gray-600 dark:text-gray-300">
              VIRMS refreshed to the latest version ({version}).
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleDismiss}
          aria-label="Dismiss app update notice"
          className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-zinc-800 dark:hover:text-gray-200 cursor-pointer"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="mt-3 flex justify-end">
        <button
          type="button"
          onClick={handleDismiss}
          className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white hover:bg-black dark:bg-white dark:text-black cursor-pointer"
        >
          <Check className="h-3.5 w-3.5" aria-hidden="true" />
          OK, Got it
        </button>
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

  useEffect(() => {
    initBeforeInstallPromptCapture();
    setDeferredPrompt(getDeferredInstallPrompt());
    setStandalone(isStandaloneApp());
    return subscribeDeferredInstallPrompt(() => {
      setDeferredPrompt(getDeferredInstallPrompt());
      setStandalone(isStandaloneApp());
    });
  }, []);

  if (hidden || standalone || dismissed) return null;

  const canInstallNative = Boolean(deferredPrompt);
  const showIosGuide = !canInstallNative && iosSafari;
  if (!canInstallNative && !showIosGuide) return null;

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
        setDismissed(true);
      } else {
        dismissInstallPrompt();
        setDismissed(true);
      }
    } finally {
      setInstalling(false);
    }
  };

  return (
    <aside
      role="region"
      aria-label="Install VIRMS app"
      className="fixed bottom-20 right-4 z-40 w-[min(92vw,370px)] rounded-2xl border border-[#e5ddd4] bg-white p-4 shadow-2xl dark:border-zinc-700 dark:bg-zinc-900 lg:bottom-4"
    >
      <div className="flex items-start justify-between gap-2.5">
        <div className="flex items-start gap-2.5">
          <img
            src="/icons/icon-192x192.png"
            alt="VIRMS app icon"
            className="h-10 w-10 shrink-0 rounded-xl border border-[#e5ddd4] dark:border-zinc-700"
          />
          <div className="min-w-0">
            <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">
              Install VIRMS App
            </h2>
            <p className="mt-0.5 text-xs text-gray-600 dark:text-gray-300">
              {canInstallNative
                ? 'Launch faster from your home screen with full-screen workspace view.'
                : 'Add VIRMS to your iPhone or iPad Home Screen via Safari.'}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleDismiss}
          aria-label="Dismiss install prompt"
          className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-zinc-800 dark:hover:text-gray-200 cursor-pointer"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {canInstallNative ? (
        <div className="mt-3 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={handleDismiss}
            className="h-8 rounded-lg border border-[#e2d8ce] px-3 text-xs font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
          >
            Later
          </button>
          <button
            type="button"
            onClick={() => void handleInstallClick()}
            disabled={installing}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white hover:bg-black disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            {installing ? 'Opening…' : 'Install App'}
          </button>
        </div>
      ) : (
        <div className="mt-3 space-y-2 rounded-xl border border-[#eee6de] bg-[#faf7f4] p-2.5 text-xs text-gray-700 dark:border-zinc-800 dark:bg-zinc-950 dark:text-gray-200">
          <ol className="space-y-1.5">
            <li className="flex items-center gap-2">
              <Share className="h-3.5 w-3.5 shrink-0 text-orange-600" aria-hidden="true" />
              <span>1. Tap the <strong>Share</strong> icon at the bottom of Safari.</span>
            </li>
            <li className="flex items-center gap-2">
              <PlusSquare className="h-3.5 w-3.5 shrink-0 text-orange-600" aria-hidden="true" />
              <span>2. Scroll down and tap <strong>Add to Home Screen</strong>.</span>
            </li>
            <li className="flex items-center gap-2">
              <Check className="h-3.5 w-3.5 shrink-0 text-orange-600" aria-hidden="true" />
              <span>3. Tap <strong>Add</strong> in the top right to install VIRMS.</span>
            </li>
          </ol>
          <div className="flex justify-end pt-1">
            <button
              type="button"
              onClick={handleDismiss}
              className="h-7 rounded-lg border border-[#e2d8ce] px-2.5 text-[11px] font-bold text-gray-700 hover:bg-white dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
            >
              Later
            </button>
          </div>
        </div>
      )}
    </aside>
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
