import React, { useEffect, useState } from 'react';
import { Bell, BellOff } from 'lucide-react';
import { useLanguage } from '../../i18n/LanguageContext';
import { requestApi } from '../../api/client';

interface WebPushToggleProps {
  roleScope: 'investor' | 'owner';
  companyId?: string | null;
  authenticated?: boolean;
}

function urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; i += 1) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

export const WebPushToggle: React.FC<WebPushToggleProps> = ({
  roleScope,
  companyId,
  authenticated = false,
}) => {
  const { t } = useLanguage();
  const [supported] = useState(() => (
    typeof window !== 'undefined' &&
    'serviceWorker' in navigator &&
    'PushManager' in window &&
    'Notification' in window
  ));
  const [vapidKey, setVapidKey] = useState<string>('');
  const [subscribed, setSubscribed] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!supported || !authenticated || !companyId) return;
    let active = true;
    void (async () => {
      try {
        const res = await requestApi<{ enabled: boolean; public_key: string }>('/api/v1/auth/push/vapid-key/');
        if (!active || !res.enabled || !res.public_key) return;
        setVapidKey(res.public_key);
        const reg = await navigator.serviceWorker.getRegistration('/sw.js');
        if (reg) {
          const existing = await reg.pushManager.getSubscription();
          if (active) setSubscribed(Boolean(existing));
        }
      } catch {
        // Silently ignore when push is not configured.
      }
    })();
    return () => { active = false; };
  }, [supported, authenticated, companyId]);

  if (!supported || !vapidKey || !companyId) return null;

  const handleToggle = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const reg = await navigator.serviceWorker.register('/sw.js');
      const existing = await reg.pushManager.getSubscription();
      if (existing) {
        await requestApi('/api/v1/auth/push/subscriptions/', {
          method: 'DELETE',
          body: JSON.stringify({ company_id: companyId, endpoint: existing.endpoint }),
        });
        await existing.unsubscribe();
        setSubscribed(false);
        return;
      }
      const permission = await Notification.requestPermission();
      if (permission !== 'granted') return;
      const sub = await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(vapidKey) as unknown as BufferSource,
      });
      const json = sub.toJSON();
      await requestApi('/api/v1/auth/push/subscriptions/', {
        method: 'POST',
        body: JSON.stringify({
          company_id: companyId,
          role_scope: roleScope,
          endpoint: sub.endpoint,
          keys: json.keys || {},
        }),
      });
      setSubscribed(true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <button
      type="button"
      onClick={() => void handleToggle()}
      disabled={busy}
      className={`virms-glass-pill inline-flex h-9 items-center gap-1.5 rounded-full border px-3 text-xs font-bold transition cursor-pointer disabled:opacity-50 ${
        subscribed
          ? 'border-emerald-300 bg-emerald-50/90 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200'
          : 'border-[#e5ddd4] bg-white/80 text-gray-700 hover:bg-white dark:border-zinc-700 dark:bg-zinc-900/80 dark:text-gray-200'
      }`}
      title={t('push.title')}
    >
      {subscribed ? <Bell className="h-3.5 w-3.5" /> : <BellOff className="h-3.5 w-3.5" />}
      <span className="hidden sm:inline">{subscribed ? t('push.enabled') : t('push.enable')}</span>
    </button>
  );
};
