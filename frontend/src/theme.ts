// Light unless the person picked dark. index.html applies the saved choice
// before the first paint, so the page never flashes the other one.
export type Theme = 'light' | 'dark'

const KEY = 'healaura:theme'
/** The phone's status bar follows the page. The dark one is repeated in index.html. */
const BAR: Record<Theme, string> = { light: '#fff6ef', dark: '#1b1312' }

export function currentTheme(): Theme {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'
}

export function setTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', BAR[theme])
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    /* stays for this visit only */
  }
}
