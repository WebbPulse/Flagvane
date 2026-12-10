/**
 * Browser entry point: builds the API client and mounts the console into the
 * root element.
 */

import { createApiClient } from '@webbpulse/api-client';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';

import { createFlagvaneApi } from './api/flagvane';
import { App } from './App';
import { createStaticTokenProvider } from './auth/token-provider';
import { loadConsoleConfig } from './config';

const container = document.getElementById('root');
if (container === null) {
  throw new Error('The #root element is missing from index.html.');
}

const config = loadConsoleConfig(import.meta.env);
const api = createFlagvaneApi(
  createApiClient({
    baseUrl: config.apiBaseUrl,
    auth: createStaticTokenProvider(),
    probePath: '/health',
  }),
);

createRoot(container).render(
  <StrictMode>
    <BrowserRouter>
      <App api={api} />
    </BrowserRouter>
  </StrictMode>,
);
