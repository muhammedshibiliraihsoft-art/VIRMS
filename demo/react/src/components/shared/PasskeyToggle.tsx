import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { Fingerprint, Trash2, X } from 'lucide-react';
import { authApi } from '../../api/authApi';
import { useOptionalAuth } from '../../auth/AuthContext';
import {
  disableDeviceBiometricLock,
  enableDeviceBiometricLock,
  isWebAuthnSupported,
  prefetchRegisterOptions,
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
          prefetchRegisterOptions();
          setOpen(true);
          void loadCredentials();
        }}
        title={activeCount > 0 ? 'Fingerprint / Face ID enabled' : 'Set up Fingerprint / Face ID'}
        aria-label="Fingerprint and Face ID settings"
        className={
          iconOnly
            ? 'relative inline-flex h-10 w-10 items-center justify-center rounded-full border border-[#0f97d0]/20 bg-white/55 text-slate-900 shadow-[0_2px_6px_rgba(15,23,42,0.06),inset_0_1px_1px_rgba(255,255,255,0.7)] backdrop-blur-xl transition hover:scale-105 hover:bg-white/80 dark:border-sky-400/20 dark:bg-white/10 dark:text-white cursor-pointer'
            : 'relative inline-flex h-10 items-center gap-2 rounded-full border border-gray-200/80 bg-white px-3.5 text-xs font-semibold text-gray-700 shadow-2xs transition hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 dark:hover:bg-zinc-700 cursor-pointer'
        }
      >
        <Fingerprint className={`h-5 w-5 ${activeCount > 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-[#0f97d0]'}`} />
        {!iconOnly && <span className="hidden md:inline">{activeCount > 0 ? 'Biometrics On' : 'Face ID / Touch'}</span>}
      </button>

      {open && typeof document !== 'undefined' && createPortal(
        <div
          className="fixed inset-0 z-[90] flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-md"
          role="dialog"
          aria-modal="true"
          aria-label="Fingerprint and Face ID Passkeys"
          onClick={(e) => {
            if (e.target === e.currentTarget) setOpen(false);
          }}
        >
          <div className="w-full max-w-sm rounded-3xl border border-sky-200/70 bg-white/95 p-5 shadow-2xl shadow-sky-900/25 backdrop-blur-2xl dark:border-sky-900/50 dark:bg-slate-900/95">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-sky-400/20 to-[#0f97d0]/25 text-[#0f97d0] ring-1 ring-sky-400/30">
                  <Fingerprint className="h-5 w-5" />
                </div>
                <div className="min-w-0">
                  <h2 className="text-base font-bold text-gray-950 dark:text-white">Fingerprint &amp; Face ID</h2>
                  <p className="text-xs text-gray-500 dark:text-gray-400">Unlock Mullas Garage faster on this device.</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Close"
                className="rounded-full p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-zinc-800 dark:hover:text-gray-200 cursor-pointer shrink-0"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-3">
              <div>
                <label htmlFor="passkey-device-name" className="mb-1.5 block text-xs font-semibold text-gray-700 dark:text-gray-300">
                  Device label (optional)
                </label>
                <input
                  id="passkey-device-name"
                  type="text"
                  maxLength={80}
                  value={deviceName}
                  onChange={(e) => setDeviceName(e.target.value)}
                  placeholder="e.g. My Phone, Office Laptop"
                  className="h-11 w-full rounded-2xl border border-gray-200 bg-white px-3.5 text-sm text-gray-900 outline-none focus:border-[#0f97d0] focus:ring-2 focus:ring-[#0f97d0]/20 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                />
              </div>
              <button
                type="button"
                onClick={handleRegister}
                disabled={busy}
                className="inline-flex h-11 w-full items-center justify-center gap-2 whitespace-nowrap rounded-2xl bg-gradient-to-r from-[#0ea5e9] via-[#0f97d0] to-[#0284c7] px-4 text-sm font-bold text-white shadow-lg shadow-sky-500/25 transition hover:brightness-105 disabled:opacity-50 cursor-pointer"
              >
                <Fingerprint className="h-5 w-5 shrink-0" />
                <span>{busy ? 'Waiting for Biometrics…' : 'Enable Fingerprint / Face ID'}</span>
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
                <ul className="space-y-2 max-h-44 overflow-y-auto">
                  {credentials.map((cred) => (
                    <li
                      key={cred.id}
                      className="flex items-center justify-between gap-2 rounded-2xl border border-gray-100 bg-gray-50 px-3.5 py-2.5 dark:border-zinc-800 dark:bg-zinc-950"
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
                        className="rounded-full p-1.5 text-gray-400 hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-950/40 dark:hover:text-rose-300 cursor-pointer shrink-0"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>,
        document.body
      )}
    </>
  );
};
