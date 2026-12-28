/**
 * Browser entry point: builds the session and API clients and mounts the
 * console into the root element.
 */

import { createApiClient } from '@webbpulse/api-client';
import { createAuthClient } from '@webbpulse/auth';
import { identityOriginFrom } from '@webbpulse/auth/browser';
import './styles/index.css';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';

import { createFlagvaneApi } from './api/flagvane';
import { App } from './App';
import { themeStore } from './components/theme-store';
import { loadConsoleConfig } from './config';
import { captureInviteToken } from './pages/accept-invite/invite-token';

captureInviteToken();
themeStore.apply();

const container = document.getElementById('root');
if (container === null) {
  throw new Error('The #root element is missing from index.html.');
}

const config = loadConsoleConfig(import.meta.env);
const auth = createAuthClient({ baseUrl: config.apiBaseUrl });
const api = createFlagvaneApi(
  createApiClient({
    baseUrl: config.apiBaseUrl,
    auth,
    probePath: '/health',
  }),
);

createRoot(container).render(
  <StrictMode>
    <BrowserRouter>
      <App api={api} auth={auth} identityOrigin={identityOriginFrom(config.apiBaseUrl)} />
    </BrowserRouter>
  </StrictMode>,
);
