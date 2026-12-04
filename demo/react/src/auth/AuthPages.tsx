import React, { FormEvent, useEffect, useRef, useState } from 'react';
import { Fingerprint } from 'lucide-react';
import { ApiError } from '../api/apiError';
import { authApi } from '../api/authApi';
import { useAuth } from './AuthContext';
import {
  enableDeviceBiometricLock,
  hasDeviceBiometricRegistered,
  isWebAuthnSupported,
  prefetchRegisterOptions,
  registerPasskey,
} from './webauthnClient';
import { CarWashLoader } from '../components/shared/CarWashLoader';
import { useLanguage } from '../i18n/LanguageContext';

function authErrorMessage(error: unknown, login = false): string {
  if (error instanceof Error && error.message === 'A single authorized Company context could not be verified.') {
    return 'Company access could not be verified. Contact your administrator before continuing.';
  }
  if (error instanceof ApiError) {
    if (login && error.status === 401) return 'Login ID or password is incorrect.';
    const fieldMessages = Object.values(error.fieldErrors).flat();
    return fieldMessages[0] || error.message;
  }
  return 'The request could not be completed. Try again.';
}

export const AuthLoadingPage: React.FC = () => (
  <CarWashLoader fullscreen subtitle="Waking up server & checking session…" />
);

export const AuthUnavailablePage: React.FC = () => {
  const { error, retryBootstrap } = useAuth();
  const [retrying, setRetrying] = useState(false);
  const [message, setMessage] = useState('');
  const displayError = message || (error ? authErrorMessage(error) : '');

  const handleRetry = async () => {
    setRetrying(true);
    setMessage('');
    try {
      await retryBootstrap();
    } catch (retryError) {
      setMessage(authErrorMessage(retryError));
    } finally {
      setRetrying(false);
    }
  };

  return (
    <AuthFrame>
      <h1 className="text-xl font-bold text-gray-950 dark:text-white">Session check unavailable</h1>
      <p className="mt-2 text-sm text-gray-600 dark:text-gray-300">
        Mullas Garage could not verify your session. No protected workspace data was opened.
      </p>
      {displayError && <p className="mt-3 text-sm text-rose-700 dark:text-rose-300" role="alert">{displayError}</p>}
      <button className={primaryButtonClass} type="button" onClick={handleRetry} disabled={retrying}>
        {retrying ? 'Checking…' : 'Retry'}
      </button>
    </AuthFrame>
  );
};

export const LoginPage: React.FC = () => {
  const { login, loginWithPasskey } = useAuth();
  const [loginId, setLoginId] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [biometricSubmitting, setBiometricSubmitting] = useState(false);
  const biometricSupported = isWebAuthnSupported();
  const autoBiometricRef = useRef(false);
  const [forgotMode, setForgotMode] = useState(false);
  const [resetLoginId, setResetLoginId] = useState('');
  const [resetNote, setResetNote] = useState('');
  const [resetError, setResetError] = useState('');
  const [resetConfirmation, setResetConfirmation] = useState('');
  const [resetSubmitting, setResetSubmitting] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    setError('');
    try {
      await login(loginId, password);
      setPassword('');
    } catch (loginError) {
      setError(authErrorMessage(loginError, true));
    } finally {
      setSubmitting(false);
    }
  };

  const handleBiometricSignIn = async (isAuto = false) => {
    if (submitting || biometricSubmitting) return;
    setBiometricSubmitting(true);
    setError('');
    try {
      await loginWithPasskey(loginId.trim() || undefined);
    } catch (bioError) {
      if (bioError instanceof Error && bioError.name === 'NotAllowedError') {
        if (!isAuto) {
          setError('Biometric sign-in was cancelled or timed out.');
        }
      } else if (bioError instanceof ApiError) {
        setError(authErrorMessage(bioError, false));
      } else if (bioError instanceof Error) {
        if (!isAuto) setError(bioError.message);
      } else {
        setError('Biometric sign-in failed. Use your Login ID and password.');
      }
    } finally {
      setBiometricSubmitting(false);
    }
  };

  useEffect(() => {
    if (autoBiometricRef.current || !hasDeviceBiometricRegistered()) return;
    autoBiometricRef.current = true;
    void handleBiometricSignIn(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleOpenForgotPassword = () => {
    setResetLoginId(loginId.trim());
    setResetNote('');
    setResetError('');
    setResetConfirmation('');
    setForgotMode(true);
  };

  const handleResetRequestSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (resetSubmitting) return;
    const trimmedLogin = resetLoginId.trim();
    if (!trimmedLogin) {
      setResetError('Enter your Login ID to request a password reset.');
      return;
    }
    setResetSubmitting(true);
    setResetError('');
    setResetConfirmation('');
    try {
      const result = await authApi.requestPasswordReset(trimmedLogin, resetNote.trim());
      setResetConfirmation(
        result.detail ||
          'If this login ID exists, your reset request has been sent to your Company Accountant or Support.'
      );
      setResetNote('');
    } catch (requestError) {
      setResetError(authErrorMessage(requestError));
    } finally {
      setResetSubmitting(false);
    }
  };

  return (
    <AuthFrame>
      <div className="mb-5 flex items-center gap-3">
        <img
          src="/logo-glass.png"
          alt="Mullas Garage"
          className="h-11 w-11 rounded-full shadow-md shadow-sky-500/25 shrink-0"
        />
        <div>
          <p className="text-sm font-extrabold tracking-tight text-slate-900 dark:text-white">Mullas Garage</p>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-[#0f97d0]">Operations &amp; Finance</p>
        </div>
      </div>

      {forgotMode ? (
        <>
          <h1 className="text-xl font-bold text-gray-950 dark:text-white">Reset password</h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
            Submit your Login ID. Your Company Accountant or Support will issue a one-time temporary password.
          </p>
          <form className="mt-5 space-y-4" onSubmit={handleResetRequestSubmit} noValidate>
            <div>
              <label className="mb-1.5 block text-sm font-semibold text-gray-800 dark:text-gray-200" htmlFor="reset-login-id">
                Login ID
              </label>
              <input
                id="reset-login-id"
                name="reset_login_id"
                type="text"
                autoComplete="username"
                required
                value={resetLoginId}
                onChange={(event) => setResetLoginId(event.target.value)}
                className={inputClass}
                aria-invalid={Boolean(resetError)}
                aria-describedby={resetError ? 'reset-request-error' : undefined}
              />
            </div>
            <div>
              <label className="mb-1.5 block text-sm font-semibold text-gray-800 dark:text-gray-200" htmlFor="reset-note">
                Note (optional)
              </label>
              <input
                id="reset-note"
                name="reset_note"
                type="text"
                maxLength={200}
                value={resetNote}
                onChange={(event) => setResetNote(event.target.value)}
                placeholder="Short context for your accountant or support"
                className={inputClass}
              />
            </div>
            {resetError && (
              <p id="reset-request-error" className="text-sm text-rose-700 dark:text-rose-300" role="alert">
                {resetError}
              </p>
            )}
            {resetConfirmation && (
              <div
                role="status"
                className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-200"
              >
                {resetConfirmation}
              </div>
            )}
            <button
              className={primaryButtonClass}
              type="submit"
              disabled={resetSubmitting || !resetLoginId.trim()}
            >
              {resetSubmitting ? 'Sending request…' : 'Send reset request'}
            </button>
            <button
              type="button"
              onClick={() => {
                setForgotMode(false);
                setResetError('');
                setResetConfirmation('');
              }}
              className="inline-flex min-h-10 w-full items-center justify-center rounded-xl border border-gray-200 bg-white px-4 py-2 text-sm font-semibold text-gray-700 transition hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 dark:hover:bg-zinc-700/60"
            >
              Back to sign in
            </button>
          </form>
        </>
      ) : (
        <>
          <h1 className="text-xl font-bold text-gray-950 dark:text-white">Sign in</h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">Use your Login ID and password.</p>
          <form className="mt-5 space-y-4" onSubmit={handleSubmit} noValidate>
            <div>
              <label className="mb-1.5 block text-sm font-semibold text-gray-800 dark:text-gray-200" htmlFor="login-id">Login ID</label>
              <input
                id="login-id"
                name="login_id"
                type="text"
                autoComplete="username webauthn"
                required
                value={loginId}
                onChange={(event) => setLoginId(event.target.value)}
                className={inputClass}
                aria-invalid={Boolean(error)}
                aria-describedby={error ? 'login-error' : undefined}
              />
            </div>
            <div>
              <label className="mb-1.5 block text-sm font-semibold text-gray-800 dark:text-gray-200" htmlFor="password">Password</label>
              <input
                id="password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                className={inputClass}
                aria-invalid={Boolean(error)}
                aria-describedby={error ? 'login-error' : undefined}
              />
            </div>
            {error && <p id="login-error" className="text-sm text-rose-700 dark:text-rose-300" role="alert">{error}</p>}
            <button className={primaryButtonClass} type="submit" disabled={submitting || biometricSubmitting || !loginId || !password}>
              {submitting ? 'Signing in…' : 'Sign in'}
            </button>
            {biometricSupported && (
              <button
                type="button"
                onClick={() => void handleBiometricSignIn(false)}
                disabled={submitting || biometricSubmitting}
                className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xl border border-gray-200 bg-gray-50 px-4 py-2.5 text-sm font-semibold text-gray-800 transition hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-800/80 dark:text-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <Fingerprint className="h-4 w-4 text-[var(--theme-primary)]" />
                {biometricSubmitting ? 'Verifying Biometrics…' : 'Sign in with Fingerprint / Face ID'}
              </button>
            )}
            <div className="pt-1 text-center">
              <button
                type="button"
                onClick={handleOpenForgotPassword}
                className="text-xs font-semibold text-[var(--theme-primary)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--theme-primary)] rounded cursor-pointer"
              >
                Forgot password?
              </button>
            </div>
          </form>
        </>
      )}
    </AuthFrame>
  );
};

export const FirstPasswordPage: React.FC = () => {
  const { changePassword } = useAuth();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    if (Array.from(newPassword).length < 6) {
      setError('Password must contain at least 6 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('The new passwords do not match.');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      await changePassword(currentPassword, newPassword, confirmPassword);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
    } catch (changeError) {
      setError(authErrorMessage(changeError));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthFrame>
      <div className="flex items-center gap-2.5">
        <img src="/logo-glass.png" alt="Mullas Garage" className="h-8 w-8 rounded-full shadow-sm" />
        <p className="text-xs font-bold uppercase tracking-widest text-[#0f97d0]">Mullas Garage</p>
      </div>
      <h1 className="mt-2 text-xl font-bold text-gray-950 dark:text-white">Change your temporary password</h1>
      <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">Use at least 6 characters. Numbers, letters, and symbols are allowed.</p>
      <form className="mt-5 space-y-4" onSubmit={handleSubmit} noValidate>
        <PasswordField id="current-password" label="Current password" value={currentPassword} onChange={setCurrentPassword} autoComplete="current-password" errorId={error ? 'password-change-error' : undefined} />
        <PasswordField id="new-password" label="New password" value={newPassword} onChange={setNewPassword} autoComplete="new-password" errorId={error ? 'password-change-error' : undefined} ariaInvalid={error === 'The new passwords do not match.'} />
        <PasswordField id="confirm-password" label="Confirm new password" value={confirmPassword} onChange={setConfirmPassword} autoComplete="new-password" errorId={error ? 'password-change-error' : undefined} ariaInvalid={error === 'The new passwords do not match.'} />
        {error && <p id="password-change-error" className="text-sm text-rose-700 dark:text-rose-300" role="alert">{error}</p>}
        <button className={primaryButtonClass} type="submit" disabled={submitting || !currentPassword || !newPassword || !confirmPassword}>
          {submitting ? 'Updating…' : 'Update password'}
        </button>
      </form>
    </AuthFrame>
  );
};

const AuthFrame: React.FC<React.PropsWithChildren> = ({ children }) => (
  <main className="relative min-h-screen flex items-center justify-center overflow-hidden bg-gradient-to-br from-sky-50 via-white to-cyan-100/70 dark:from-slate-950 dark:via-slate-900 dark:to-sky-950/60 p-4">
    <div className="pointer-events-none absolute -top-24 -left-24 h-72 w-72 rounded-full bg-sky-400/20 blur-3xl dark:bg-sky-500/15" aria-hidden="true" />
    <div className="pointer-events-none absolute -bottom-24 -right-24 h-72 w-72 rounded-full bg-cyan-400/20 blur-3xl dark:bg-cyan-500/15" aria-hidden="true" />
    <section
      className="relative w-full max-w-sm rounded-3xl border border-sky-200/80 bg-white/90 p-6 shadow-2xl shadow-sky-500/10 backdrop-blur-xl dark:border-sky-900/50 dark:bg-slate-900/90"
      aria-label="Mullas Garage authentication"
    >
      {children}
    </section>
  </main>
);

const PasswordField: React.FC<{
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  autoComplete: string;
  errorId?: string;
  ariaInvalid?: boolean;
}> = ({ id, label, value, onChange, autoComplete, errorId, ariaInvalid = false }) => (
  <div>
    <label className="mb-1.5 block text-sm font-semibold text-gray-800 dark:text-gray-200" htmlFor={id}>{label}</label>
    <input
      id={id}
      name={id}
      type="password"
      autoComplete={autoComplete}
      required
      value={value}
      onChange={(event) => onChange(event.target.value)}
      className={inputClass}
      aria-invalid={ariaInvalid}
      aria-describedby={errorId}
    />
  </div>
);

const inputClass = 'h-11 w-full rounded-xl border border-gray-300 bg-white px-3 text-sm text-gray-900 outline-none transition focus:border-[var(--theme-primary)] focus:ring-2 focus:ring-[var(--theme-primary-soft)] dark:border-zinc-700 dark:bg-zinc-800 dark:text-white';
const primaryButtonClass = 'mt-2 inline-flex min-h-11 w-full items-center justify-center rounded-xl bg-gradient-to-r from-[#0ea5e9] via-[#0f97d0] to-[#0284c7] px-4 py-2 text-sm font-bold text-white shadow-md shadow-sky-500/25 transition hover:brightness-105 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0f97d0] focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer';

export const BiometricLockScreen: React.FC = () => {
  const { user, unlockWithBiometrics, logout } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    prefetchRegisterOptions();
  }, []);
  const attemptedRef = useRef(false);

  const handleUnlock = async (isAuto = false) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await unlockWithBiometrics();
    } catch (err) {
      if (err instanceof Error && err.name === 'NotAllowedError') {
        if (!isAuto) {
          setError('Biometric verification was cancelled. Tap below to try again.');
        }
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError('Could not verify biometrics. Try again or sign in with password.');
      }
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (attemptedRef.current) return;
    attemptedRef.current = true;
    void handleUnlock(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <AuthFrame>
      <div className="flex flex-col items-center text-center">
        <img
          src="/logo-glass.png"
          alt="Mullas Garage"
          className="h-16 w-16 rounded-full shadow-lg shadow-sky-500/25"
        />
        <p className="mt-3 text-xs font-bold uppercase tracking-widest text-[#0f97d0]">Mullas Garage</p>
        <h1 className="mt-1.5 text-xl font-bold text-gray-950 dark:text-white">Unlock with Biometrics</h1>
        <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
          Verify Fingerprint or Face ID to continue as{' '}
          <span className="font-semibold text-gray-900 dark:text-white">{user?.login_id}</span>.
        </p>

        {error && (
          <p className="mt-3 text-xs font-medium text-rose-700 dark:text-rose-300" role="alert">
            {error}
          </p>
        )}

        <button
          type="button"
          onClick={() => void handleUnlock()}
          disabled={busy}
          className={`${primaryButtonClass} mt-5 gap-2`}
        >
          <Fingerprint className="h-5 w-5" />
          {busy ? 'Verifying Biometrics…' : 'Unlock with Fingerprint / Face ID'}
        </button>

        <button
          type="button"
          onClick={() => void logout()}
          disabled={busy}
          className="mt-3 text-xs font-semibold text-gray-500 hover:text-[#0f97d0] dark:text-gray-400 cursor-pointer"
        >
          Sign in with password instead
        </button>
      </div>
    </AuthFrame>
  );
};

export const BiometricOnboardingPage: React.FC = () => {
  const { user, dismissBiometricOnboarding } = useAuth();
  const [deviceName, setDeviceName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    prefetchRegisterOptions();
  }, []);

  const handleEnable = async () => {
    if (busy || !user) return;
    setBusy(true);
    setError('');
    try {
      await registerPasskey(deviceName.trim() || 'Fingerprint / Face ID');
      enableDeviceBiometricLock(user.id);
      dismissBiometricOnboarding();
    } catch (err) {
      if (err instanceof Error && err.name === 'NotAllowedError') {
        setError('Biometric setup was cancelled. You can try again or skip for now.');
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError('Could not register biometric passkey.');
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthFrame>
      <div className="flex items-center gap-3">
        <img src="/logo-glass.png" alt="Mullas Garage" className="h-10 w-10 rounded-full shadow-sm" />
        <div>
          <p className="text-xs font-bold uppercase tracking-widest text-[#0f97d0]">Mullas Garage</p>
          <p className="text-xs text-gray-500 dark:text-gray-400">Quick Security Setup</p>
        </div>
      </div>

      <h1 className="mt-4 text-xl font-bold text-gray-950 dark:text-white">Enable Fingerprint / Face ID?</h1>
      <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
        Lock this app with your device biometrics so only you can open Mullas Garage on this device.
      </p>

      <div className="mt-4 space-y-3">
        <div>
          <label htmlFor="onboard-device-name" className="mb-1 block text-xs font-semibold text-gray-700 dark:text-gray-300">
            Device label (optional)
          </label>
          <input
            id="onboard-device-name"
            type="text"
            maxLength={80}
            value={deviceName}
            onChange={(e) => setDeviceName(e.target.value)}
            placeholder="e.g. My Phone, Office Laptop"
            className={inputClass}
          />
        </div>

        {error && (
          <p className="text-xs font-medium text-rose-700 dark:text-rose-300" role="alert">
            {error}
          </p>
        )}

        <button
          type="button"
          onClick={() => void handleEnable()}
          disabled={busy}
          className={`${primaryButtonClass} gap-2`}
        >
          <Fingerprint className="h-5 w-5" />
          {busy ? 'Waiting for Biometrics…' : 'Enable Fingerprint / Face ID'}
        </button>

        <button
          type="button"
          onClick={dismissBiometricOnboarding}
          disabled={busy}
          className="inline-flex min-h-10 w-full items-center justify-center rounded-xl border border-gray-200 bg-white px-4 py-2 text-sm font-semibold text-gray-700 transition hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 dark:hover:bg-zinc-700/60 cursor-pointer"
        >
          Skip for now
        </button>
      </div>
    </AuthFrame>
  );
};
