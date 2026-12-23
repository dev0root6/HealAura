import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './phone.css'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

// Opens the app without internet (see public/sw.js). Not in development, where it would serve old files.
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {
      /* everything else works without it */
    })
  })
}
