import { registerSW } from 'virtual:pwa-register';

const UPDATE_CHECK_INTERVAL_MS = 30 * 60 * 1000;
const VISIBILITY_THROTTLE_MS = 5 * 60 * 1000;

export function registerPwaServiceWorker(): void {
  if (typeof window === 'undefined' || !('serviceWorker' in navigator)) return;

  const hadControllerAtBoot = Boolean(navigator.serviceWorker.controller);
  let refreshing = false;

  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadControllerAtBoot || refreshing) return;
    refreshing = true;
    window.location.reload();
  });

  let lastCheckAt = Date.now();
  registerSW({
    immediate: true,
    onRegisteredSW(_swUrl, registration) {
      if (!registration) return;
      const checkUpdate = () => {
        const now = Date.now();
        if (now - lastCheckAt < VISIBILITY_THROTTLE_MS) return;
        lastCheckAt = now;
        void registration.update().catch(() => {});
      };
      window.setInterval(() => {
        lastCheckAt = Date.now();
        void registration.update().catch(() => {});
      }, UPDATE_CHECK_INTERVAL_MS);
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') {
          checkUpdate();
        }
      });
    },
  });
}
