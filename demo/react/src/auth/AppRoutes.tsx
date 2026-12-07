import React, { useEffect, useState } from 'react';
import { Navigate, Route, Routes, useNavigate } from 'react-router-dom';
import { useCompanyModuleStates } from '../api/queries';
import {
  AuthLoadingPage,
  AuthUnavailablePage,
  FirstPasswordPage,
  LoginPage,
} from './AuthPages';
import { authScopeFingerprint, AuthProvider, isPlatformUser, useAuth } from './AuthContext';
import { NotFoundPage } from './NotFoundPage';
import { CarWashLoader } from '../components/shared/CarWashLoader';

const App = React.lazy(() => import('../App'));
const BackOfficePage = React.lazy(() =>
  import('./BackOfficePage').then((module) => ({ default: module.BackOfficePage }))
);

const INITIAL_SPLASH_KEY = 'mullas_initial_splash_done';

export const AppRoutes: React.FC<{ protectedApp?: React.ReactNode }> = ({ protectedApp }) => {
  const auth = useAuth();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await auth.logout();
    navigate('/login', { replace: true });
  };

  if (auth.status === 'loading') return <AuthLoadingPage />;
  if (auth.status === 'error') return <AuthUnavailablePage />;
  if (auth.status === 'authenticated' && isPlatformUser(auth.user)) {
    return (
      <React.Suspense fallback={<AuthLoadingPage />}>
        <BackOfficePage onLogout={handleLogout} />
      </React.Suspense>
    );
  }

  const protectedContent = protectedApp ?? (
    <>
      <WorkspaceModuleStateBootstrap />
      <React.Suspense fallback={<AuthLoadingPage />}>
        <App
          onLogout={handleLogout}
          loginId={auth.user?.login_id}
          companyName={auth.currentCompany?.name}
          companyWideRoles={auth.currentCompany?.company_wide_roles}
          branchContexts={auth.currentCompany?.branches}
          branchesTruncated={auth.currentCompany?.branches_truncated}
        />
      </React.Suspense>
    </>
  );
  const scopedProtectedContent = (
    <React.Fragment key={auth.user ? authScopeFingerprint(auth.user) : 'missing-auth-context'}>
      {protectedContent}
    </React.Fragment>
  );

  return (
    <Routes>
      <Route
        path="/login"
        element={
          auth.status === 'anonymous'
            ? <LoginPage />
            : <Navigate to={auth.status === 'password_change_required' ? '/password/change' : '/'} replace />
        }
      />
      <Route
        path="/password/change"
        element={
          auth.status === 'anonymous'
            ? <Navigate to="/login" replace />
            : auth.status === 'password_change_required'
              ? <FirstPasswordPage />
              : <Navigate to="/" replace />
        }
      />
      <Route
        path="/"
        element={
          auth.status === 'anonymous'
            ? <Navigate to="/login" replace />
            : auth.status === 'password_change_required'
              ? <Navigate to="/password/change" replace />
              : scopedProtectedContent
        }
      />
      <Route
        path="*"
        element={
          auth.status === 'anonymous'
            ? <Navigate to="/login" replace />
            : auth.status === 'password_change_required'
              ? <Navigate to="/password/change" replace />
              : <NotFoundPage />
        }
      />
    </Routes>
  );
};

const WorkspaceModuleStateBootstrap: React.FC = () => {
  useCompanyModuleStates();
  return null;
};

export const AuthenticatedApplication: React.FC<{ protectedApp?: React.ReactNode }> = ({ protectedApp }) => {
  const [splashDone, setSplashDone] = useState(() => {
    if (typeof window === 'undefined') return true;
    try {
      return window.sessionStorage.getItem(INITIAL_SPLASH_KEY) === '1';
    } catch {
      return true;
    }
  });

  useEffect(() => {
    if (splashDone) return;
    const timer = window.setTimeout(() => {
      try {
        window.sessionStorage.setItem(INITIAL_SPLASH_KEY, '1');
      } catch {
        // Ignore storage restrictions
      }
      setSplashDone(true);
    }, 650);
    return () => window.clearTimeout(timer);
  }, [splashDone]);

  return (
    <AuthProvider>
      {!splashDone ? (
        <CarWashLoader fullscreen title="Mullas Garage" subtitle="Preparing your workspace…" />
      ) : (
        <AppRoutes protectedApp={protectedApp} />
      )}
    </AuthProvider>
  );
};
