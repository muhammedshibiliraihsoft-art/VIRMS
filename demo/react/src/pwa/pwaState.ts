export const SEEN_APP_VERSION_KEY = 'virms_seen_app_version';
export const INSTALL_DISMISS_UNTIL_KEY = 'virms_pwa_install_dismissed_until';
export const INSTALL_COOLDOWN_MS = 7 * 24 * 60 * 60 * 1000;

export function getAppVersion(): string {
  return typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : '1.0.0';
}

function readStorage(key: string): string | null {
  try {
    return typeof window !== 'undefined' && window.localStorage ? window.localStorage.getItem(key) : null;
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem(key, value);
    }
  } catch {
    // Ignore storage quota/privacy-mode errors cleanly.
  }
}

/**
 * Returns true only when the user upgraded from an earlier seen build version.
 * First-time visitors record the current version silently and see no update popup.
 */
export function evaluateAppUpdateStatus(currentVersion: string = getAppVersion()): boolean {
  const seen = readStorage(SEEN_APP_VERSION_KEY);
  if (seen === null) {
    writeStorage(SEEN_APP_VERSION_KEY, currentVersion);
    return false;
  }
  return seen !== currentVersion;
}

export function dismissAppUpdate(currentVersion: string = getAppVersion()): void {
  writeStorage(SEEN_APP_VERSION_KEY, currentVersion);
}

export function isStandaloneApp(): boolean {
  if (typeof window === 'undefined') return false;
  const mediaStandalone =
    typeof window.matchMedia === 'function' && window.matchMedia('(display-mode: standalone)').matches;
  const iosStandalone = Boolean(
    typeof navigator !== 'undefined' && (navigator as Navigator & { standalone?: boolean }).standalone === true,
  );
  return mediaStandalone || iosStandalone;
}

export function isIosSafariBrowser(): boolean {
  if (typeof navigator === 'undefined') return false;
  const ua = navigator.userAgent || '';
  const isIosDevice =
    /iPad|iPhone|iPod/i.test(ua) ||
    (/Macintosh/i.test(ua) && typeof navigator.maxTouchPoints === 'number' && navigator.maxTouchPoints > 1);
  if (!isIosDevice) return false;
  const isSafariEngine = /Safari/i.test(ua);
  const isThirdPartyIosBrowser = /CriOS|FxiOS|EdgiOS|OPiOS|DuckDuckGo/i.test(ua);
  return isSafariEngine && !isThirdPartyIosBrowser;
}

export function isInstallPromptDismissed(now: number = Date.now()): boolean {
  const raw = readStorage(INSTALL_DISMISS_UNTIL_KEY);
  if (!raw) return false;
  const until = Number(raw);
  return Number.isFinite(until) && until > now;
}

export function dismissInstallPrompt(now: number = Date.now()): void {
  writeStorage(INSTALL_DISMISS_UNTIL_KEY, String(now + INSTALL_COOLDOWN_MS));
}
