import { useState } from 'react'
import { Moon, Sun } from 'lucide-react'
import { currentTheme, setTheme } from '../theme'

export default function ThemeToggle() {
  const [theme, setShown] = useState(currentTheme)
  const next = theme === 'dark' ? 'light' : 'dark'
  return (
    <button
      type="button"
      className="icon-btn theme-toggle"
      onClick={() => {
        setTheme(next)
        setShown(next)
      }}
      aria-label={`Switch to ${next} mode`}
      title={`Switch to ${next} mode`}
    >
      {theme === 'dark' ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
    </button>
  )
}
