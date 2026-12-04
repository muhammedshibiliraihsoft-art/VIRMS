import React from 'react';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  clearDeferredInstallPrompt,
  initBeforeInstallPromptCapture,
} from '../../../pwa/installPromptStore';
import {
  INSTALL_COOLDOWN_MS,
  INSTALL_DISMISS_UNTIL_KEY,
  SEEN_APP_VERSION_KEY,
  getAppVersion,
} from '../../../pwa/pwaState';
import { PwaInstallPrompt, PwaPrompts, PwaUpdatePopup } from '../PwaPrompts';

const originalUserAgent = navigator.userAgent;
const originalMatchMedia = window.matchMedia;

function setUserAgent(ua: string) {
  Object.defineProperty(window.navigator, 'userAgent', {
    value: ua,
    configurable: true,
  });
}

function setStandalone(mediaMatches: boolean, iosStandalone = false) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: query === '(display-mode: standalone)' ? mediaMatches : false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
  Object.defineProperty(window.navigator, 'standalone', {
    value: iosStandalone,
    configurable: true,
  });
}

function createMemoryStorage(): Storage {
  const store = new Map<string, string>();
  return {
    get length() { return store.size; },
    clear: () => store.clear(),
    getItem: (key: string) => store.get(key) ?? null,
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    removeItem: (key: string) => { store.delete(key); },
    setItem: (key: string, value: string) => { store.set(key, String(value)); },
  };
}

describe('PWA Update Popup & Smart Install Prompt', () => {
  beforeEach(() => {
    const memoryStorage = createMemoryStorage();
    Object.defineProperty(window, 'localStorage', { value: memoryStorage, configurable: true });
    Object.defineProperty(globalThis, 'localStorage', { value: memoryStorage, configurable: true });
    clearDeferredInstallPrompt();
    setUserAgent('Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0.0.0 Safari/537.36');
    setStandalone(false, false);
  });

  afterEach(() => {
    setUserAgent(originalUserAgent);
    window.matchMedia = originalMatchMedia;
    Object.defineProperty(window.navigator, 'standalone', {
      value: undefined,
      configurable: true,
    });
  });

  it('records version silently on first visit and shows update popup once after an upgrade', async () => {
    const user = userEvent.setup();
    const { unmount } = render(<PwaUpdatePopup />);
    expect(screen.queryByRole('dialog', { name: 'Your app is updated' })).not.toBeInTheDocument();
    expect(localStorage.getItem(SEEN_APP_VERSION_KEY)).toBe(getAppVersion());
    unmount();

    localStorage.setItem(SEEN_APP_VERSION_KEY, '0.0.0-previous');
    render(<PwaUpdatePopup />);
    expect(screen.getByRole('dialog', { name: 'Your app is updated' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'OK, Got it' }));
    expect(screen.queryByRole('dialog', { name: 'Your app is updated' })).not.toBeInTheDocument();
    expect(localStorage.getItem(SEEN_APP_VERSION_KEY)).toBe(getAppVersion());

    render(<PwaUpdatePopup />);
    expect(screen.queryByRole('dialog', { name: 'Your app is updated' })).not.toBeInTheDocument();
  });

  it('captures beforeinstallprompt on Android/Chrome, triggers prompt, and respects 7-day dismiss cooldown', async () => {
    const user = userEvent.setup();
    initBeforeInstallPromptCapture();
    render(<PwaInstallPrompt />);

    const promptMock = vi.fn().mockResolvedValue(undefined);
    const installEvent = new Event('beforeinstallprompt', { cancelable: true }) as Event & {
      prompt: () => Promise<void>;
      userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform: string }>;
    };
    installEvent.prompt = promptMock;
    installEvent.userChoice = Promise.resolve({ outcome: 'dismissed', platform: 'web' });

    act(() => {
      window.dispatchEvent(installEvent);
    });

    expect(installEvent.defaultPrevented).toBe(true);
    expect(screen.getByRole('region', { name: 'Install Mullas Garage app' })).toBeInTheDocument();

    const beforeClick = Date.now();
    await user.click(screen.getByRole('button', { name: 'Install App' }));
    expect(promptMock).toHaveBeenCalledOnce();
    const dismissedUntil = Number(localStorage.getItem(INSTALL_DISMISS_UNTIL_KEY));
    expect(dismissedUntil).toBeGreaterThanOrEqual(beforeClick + INSTALL_COOLDOWN_MS - 1000);
  });

  it('shows 3-step Add to Home Screen guide on non-standalone iOS Safari and hides when standalone', async () => {
    const user = userEvent.setup();
    setUserAgent('Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1');

    const { unmount } = render(<PwaInstallPrompt />);
    expect(screen.getByText(/Add to Home Screen/i)).toBeInTheDocument();
    expect(screen.getByText(/Tap the/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Later' }));
    expect(screen.queryByRole('region', { name: 'Install Mullas Garage app' })).not.toBeInTheDocument();
    unmount();

    localStorage.clear();
    setStandalone(true, false);
    render(<PwaInstallPrompt />);
    expect(screen.queryByRole('region', { name: 'Install Mullas Garage app' })).not.toBeInTheDocument();
  });

  it('defers install prompt while the app update popup is visible until dismissed', async () => {
    const user = userEvent.setup();
    localStorage.setItem(SEEN_APP_VERSION_KEY, '0.0.0-previous');
    setUserAgent('Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1');

    render(<PwaPrompts />);
    expect(screen.getByRole('dialog', { name: 'Your app is updated' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Install Mullas Garage app' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'OK, Got it' }));
    expect(screen.getByRole('region', { name: 'Install Mullas Garage app' })).toBeInTheDocument();
  });
});
