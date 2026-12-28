/**
 * The console's light and dark mode choice, kept in this browser.
 */

import { createThemeStore } from '@webbpulse/app-shell/theme';

/** The choice between light and dark; light until the visitor picks one. */
export const themeStore = createThemeStore({
  storageKey: 'flagvane-theme',
  defaultPreference: 'light',
});
