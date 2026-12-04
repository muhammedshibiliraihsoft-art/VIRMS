import React, { useEffect, useState } from 'react';
import { Fingerprint, Trash2, X } from 'lucide-react';
import { authApi } from '../../api/authApi';
import { useOptionalAuth } from '../../auth/AuthContext';
import {
  disableDeviceBiometricLock,
  enableDeviceBiometricLock,
  isWebAuthnSupported,
  registerPasskey,
} from '../../auth/webauthnClient';

interface PasskeyToggleProps {
  authenticated?: boolean;
  iconOnly?: boolean;
}

interface PasskeyItem {
  id: string;
  device_name: string;
  created_at: string;
  last_used_at: string | null;
}

export const PasskeyToggle: React.FC<PasskeyToggleProps> = ({ authenticated = false, iconOnly = false }) => {
  const auth = useOptionalAuth();
  const [supported] = useState(() => isWebAuthnSupported());
  const [open, setOpen] = useState(false);
  const [credentials, setCredentials] = useState<PasskeyItem[]>([]);
  const [deviceName, setDeviceName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [statusMessage, setStatusMessage] = useState('');

  const loadCredentials = async () => {
    try {
      const res = await authApi.webauthnListCredentials();
      setCredentials(res.credentials || []);
    } catch {
      // Ignore silent background load failure
    }
  };

  useEffect(() => {
    if (!supported || !authenticated) return;
    void loadCredentials();
  }, [supported, authenticated]);

  if (!supported || !authenticated) return null;

  const handleRegister = async () => {
    if (busy) return;
    setBusy(true);
    setError('');
    setStatusMessage('');
    try {
      const label = deviceName.trim() || 'Fingerprint / Face ID';
      await registerPasskey(label);
      if (auth?.user?.id) {
        enableDeviceBiometricLock(auth.user.id);
      }
      setDeviceName('');
      setStatusMessage('Fingerprint / Face ID passkey added for this device.');
      await loadCredentials();
    } catch (err) {
      if (err instanceof Error && err.name === 'NotAllowedError') {
        setError('Biometric setup was cancelled or timed out.');
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError('Could not register biometric passkey.');
      }
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (busy) return;
    setBusy(true);
    setError('');
    setStatusMessage('');
    try {
      await authApi.webauthnDeleteCredential(id);
      setCredentials((prev) => {
        const next = prev.filter((item) => item.id !== id);
        if (next.length === 0) {
          disableDeviceBiometricLock();
        }
        return next;
      });
      setStatusMessage('Passkey removed.');
    } catch {
      setError('Could not remove passkey.');
    } finally {
      setBusy(false);
    }
  };

  const activeCount = credentials.length;

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setError('');
          setStatusMessage('');
          setOpen(true);
          void loadCredentials();
        }}
        title={activeCount > 0 ? 'Fingerprint / Face ID enabled' : 'Set up Fingerprint / Face ID'}
        aria-label="Fingerprint and Face ID settings"
        className={
          iconOnly
            ? 'relative inline-flex h-11 w-11 items-center justify-center rounded-xl border border-white/50 bg-white/65 text-gray-800 shadow-sm backdrop-blur-md transition hover:scale-105 hover:bg-white/85 dark:border-white/15 dark:bg-zinc-800/70 dark:text-gray-100 cursor-pointer'
            : 'relative inline-flex h-10 items-center gap-2 rounded-full border border-gray-200/80 bg-white px-3.5 text-xs font-semibold text-gray-700 shadow-2xs transition hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 dark:hover:bg-zinc-700 cursor-pointer'
        }
      >
        <Fingerprint className={`h-5 w-5 ${activeCount > 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-[#0f97d0]'}`} />
        {!iconOnly && <span className="hidden md:inline">{activeCount > 0 ? 'Biometrics On' : 'Face ID / Touch'}</span>}
      </button>

      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-label="Fingerprint and Face ID Passkeys"
        >
          <div className="w-full max-w-md rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--theme-primary)]/10 text-[var(--theme-primary)]">
                  <Fingerprint className="h-5 w-5" />
                </div>
                <div>
                  <h2 className="text-base font-bold text-gray-950 dark:text-white">Fingerprint &amp; Face ID</h2>
                  <p className="text-xs text-gray-500 dark:text-gray-400">Sign in faster on this device using biometrics.</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Close"
                className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-zinc-800 dark:hover:text-gray-200 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-3">
              <div>
                <label htmlFor="passkey-device-name" className="mb-1 block text-xs font-semibold text-gray-700 dark:text-gray-300">
                  Device label (optional)
                </label>
                <input
                  id="passkey-device-name"
                  type="text"
                  maxLength={80}
                  value={deviceName}
                  onChange={(e) => setDeviceName(e.target.value)}
                  placeholder="e.g. iPhone Face ID, MacBook Touch ID"
                  className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                />
              </div>
              <button
                type="button"
                onClick={handleRegister}
                disabled={busy}
                className="inline-flex min-h-10 w-full items-center justify-center gap-2 rounded-xl bg-[var(--theme-primary)] px-4 py-2 text-sm font-semibold text-white transition hover:opacity-95 disabled:opacity-50 cursor-pointer"
              >
                <Fingerprint className="h-4 w-4" />
                {busy ? 'Waiting for Biometrics…' : 'Enable Fingerprint / Face ID'}
              </button>

              {error && (
                <p className="text-xs font-medium text-rose-700 dark:text-rose-300" role="alert">
                  {error}
                </p>
              )}
              {statusMessage && (
                <p className="text-xs font-medium text-emerald-700 dark:text-emerald-300" role="status">
                  {statusMessage}
                </p>
              )}
            </div>

            <div className="mt-5 border-t border-gray-100 pt-4 dark:border-zinc-800">
              <div className="mb-2 text-[11px] font-bold uppercase tracking-wider text-gray-400">
                Registered Devices ({credentials.length})
              </div>
              {credentials.length === 0 ? (
                <p className="text-xs text-gray-500 dark:text-gray-400">No biometric passkeys registered yet.</p>
              ) : (
                <ul className="space-y-2 max-h-48 overflow-y-auto">
                  {credentials.map((cred) => (
                    <li
                      key={cred.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-gray-100 bg-gray-50 px-3 py-2 dark:border-zinc-800 dark:bg-zinc-950"
                    >
                      <div className="min-w-0">
                        <div className="truncate text-xs font-semibold text-gray-900 dark:text-white">{cred.device_name}</div>
                        <div className="text-[10px] text-gray-500 dark:text-gray-400">
                          Added {new Date(cred.created_at).toLocaleDateString()}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => handleDelete(cred.id)}
                        disabled={busy}
                        aria-label={`Remove ${cred.device_name}`}
                        className="rounded-lg p-1.5 text-gray-400 hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-950/40 dark:hover:text-rose-300 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
};
