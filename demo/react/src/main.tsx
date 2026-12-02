import React from 'react';
import ReactDOM from 'react-dom/client';
import { QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter } from 'react-router-dom';
import { AuthenticatedApplication } from './auth/AppRoutes';
import { createVirmsQueryClient } from './api/queryClient';
import { LanguageProvider } from './i18n/LanguageContext';
import { initBeforeInstallPromptCapture } from './pwa/installPromptStore';
import { registerPwaServiceWorker } from './pwa/registerPwa';
import './index.css';

initBeforeInstallPromptCapture();
registerPwaServiceWorker();

const queryClient = createVirmsQueryClient();

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <LanguageProvider>
        <BrowserRouter>
          <AuthenticatedApplication />
        </BrowserRouter>
      </LanguageProvider>
    </QueryClientProvider>
  </React.StrictMode>
);
