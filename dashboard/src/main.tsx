import '@gravity-ui/uikit/styles/fonts.css';
import '@gravity-ui/uikit/styles/styles.css';
import './styles.css';

import { ThemeProvider } from '@gravity-ui/uikit';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { createApiClient } from './api/client';
import { App } from './components/App';
import { parseConfig } from './config';

const config = parseConfig(import.meta.env);
const api = createApiClient(config.apiBaseUrl);
const root = document.getElementById('root');
if (!root) throw new Error('#root element missing');

createRoot(root).render(
  <StrictMode>
    <ThemeProvider theme="system">
      <App api={api} />
    </ThemeProvider>
  </StrictMode>,
);
