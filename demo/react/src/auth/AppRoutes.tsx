import React, { useEffect } from 'react';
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

const loadAppModule = () => import('../App');
const App = React.lazy(loadAppModule);
const BackOfficePage = React.lazy(() =>
  import('./BackOfficePage').then((module) => ({ default: module.BackOfficePage }))
);

export const AppRoutes: React.FC<{ protectedApp?: React.ReactNode }> = ({ protectedApp }) => {
  const auth = useAuth();
  const navigate = useNavigate();

  // Warm the authenticated app chunk in the background while an anonymous user signs in.
  useEffect(() => {
    if (auth.status !== 'anonymous' || protectedApp) return;
    if (import.meta.env.MODE === 'test') return;
    const timer = window.setTimeout(() => {
      void loadAppModule();
    }, 150);
    return () => window.clearTimeout(timer);
  }, [auth.status, protectedApp]);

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

export const AuthenticatedApplication: React.FC<{ protectedApp?: React.ReactNode }> = ({ protectedApp }) => (
  <AuthProvider>
    <AppRoutes protectedApp={protectedApp} />
  </AuthProvider>
);
