import { useEffect, useState } from 'react'
import { AuthError, fetchMe, finishGoogleSignIn, getToken, logout } from './api'
import type { User } from './api'
import BootScreen from './components/BootScreen'
import Landing from './components/Landing'
import Login from './components/Login'
import ForgotPassword from './components/ForgotPassword'
import Signup from './components/Signup'
import AppShell from './components/AppShell'
import Offline from './components/Offline'
import { useBack } from './hooks/useBack'
import { usePhone } from './hooks/usePhone'
import { keepPlan } from './offlinePlan'
import { googleNotice, readGoogleResult } from './google'

type View = 'landing' | 'login' | 'signup' | 'forgot' | 'app' | 'offline'

// Read once per page load (not per render, and not twice under StrictMode):
// the full loading screen plays on the first visit of a browser session.
const FIRST_VISIT = (() => {
  try {
    const seen = sessionStorage.getItem('healaura:splash') === '1'
    sessionStorage.setItem('healaura:splash', '1')
    return !seen
  } catch {
    return true
  }
})()

// Also read once: the address is cleaned up straight away.
const GOOGLE_RESULT = readGoogleResult()
let googleSignIn: Promise<User> | null = null

export default function App() {
  const [user, setUser] = useState<User | null>(null)
  const [view, setView] = useState<View>('landing')
  // The phone's Back button steps out of these screens instead of closing the app.
  const phone = usePhone()
  useBack(phone && (view === 'login' || view === 'signup' || view === 'forgot'), () => setView('landing'))
  useBack(phone && view === 'forgot', () => setView('login'))
  const [booting, setBooting] = useState(true)
  const [googleError, setGoogleError] = useState(() => googleNotice(GOOGLE_RESULT))
  // The loading screen gets a moment to breathe on the first visit of a
  // session, and a quick fade after that. It then plays its exit.
  const [minShown, setMinShown] = useState(false)
  const [splashGone, setSplashGone] = useState(false)

  useEffect(() => {
    const id = setTimeout(() => setMinShown(true), FIRST_VISIT ? 2600 : 700)
    return () => clearTimeout(id)
  }, [])

  const ready = !booting && minShown
  useEffect(() => {
    if (!ready) return
    const id = setTimeout(() => setSplashGone(true), 600)
    return () => clearTimeout(id)
  }, [ready])

  // Resume an existing session on load.
  useEffect(() => {
    if (GOOGLE_RESULT?.startsWith('signin=')) {
      // The code works once, so StrictMode's second run shares the first one's request.
      googleSignIn ??= finishGoogleSignIn(GOOGLE_RESULT.slice('signin='.length))
      googleSignIn
        .then((u) => {
          setUser(u)
          setView('app')
        })
        .catch((err) => {
          setGoogleError(err instanceof Error ? err.message : String(err))
          setView('login')
        })
        .finally(() => setBooting(false))
      return
    }
    if (!getToken()) {
      if (GOOGLE_RESULT) setView('login')
      setBooting(false)
      return
    }
    fetchMe()
      .then((u) => {
        setUser(u)
        setView('app')
      })
      .catch((err) => {
        // An expired sign-in goes to the landing page; anything else means we couldn't reach HealAura.
        if (err instanceof AuthError) keepPlan(null)
        else setView('offline')
      })
      .finally(() => setBooting(false))
  }, [])

  function handleLoggedIn(u: User) {
    setUser(u)
    setView('app')
  }

  async function handleLogout() {
    await logout()
    setUser(null)
    setView('landing')
  }

  let content
  if (view === 'app' && user) {
    content = <AppShell user={user} onLogout={handleLogout} onUserChange={setUser} googleResult={GOOGLE_RESULT} />
  } else if (view === 'offline') {
    content = <Offline />
  } else if (view === 'login') {
    content = (
      <Login
        notice={googleError}
        onLoggedIn={handleLoggedIn}
        onBack={() => setView('landing')}
        onSignUp={() => setView('signup')}
        onForgot={() => setView('forgot')}
      />
    )
  } else if (view === 'forgot') {
    content = <ForgotPassword onReset={handleLoggedIn} onBack={() => setView('login')} />
  } else if (view === 'signup') {
    content = (
      <Signup
        onSignedUp={handleLoggedIn}
        onBack={() => setView('landing')}
        onSignIn={() => setView('login')}
      />
    )
  } else {
    content = <Landing onSignIn={() => setView('login')} onSignUp={() => setView('signup')} />
  }

  if (!ready) return <BootScreen />
  return (
    <>
      {!splashGone && <BootScreen leaving />}
      {content}
    </>
  )
}
