import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ArrowLeft, MailCheck } from 'lucide-react'
import { requestPasswordReset, resetPassword } from '../api'
import type { User } from '../api'
import Logo from './Logo'

interface ForgotPasswordProps {
  onReset: (user: User) => void
  onBack: () => void
}

const RESEND_SECONDS = 60

/** Two steps: email -> emailed 6-digit code and a new password. */
export default function ForgotPassword({ onReset, onBack }: ForgotPasswordProps) {
  const [step, setStep] = useState<'email' | 'reset'>('email')
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [devDelivery, setDevDelivery] = useState(false)
  const [resendIn, setResendIn] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (resendIn <= 0) return
    const id = setTimeout(() => setResendIn((s) => s - 1), 1000)
    return () => clearTimeout(id)
  }, [resendIn])

  async function run(action: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  function sendCode(e?: FormEvent) {
    e?.preventDefault()
    run(async () => {
      const res = await requestPasswordReset(email.trim())
      setDevDelivery(res.delivery === 'log')
      setCode('')
      setResendIn(RESEND_SECONDS)
      setStep('reset')
    })
  }

  function savePassword(e: FormEvent) {
    e.preventDefault()
    if (password !== confirm) {
      setError("Passwords don't match.")
      return
    }
    run(async () => {
      const { user } = await resetPassword(email.trim(), code, password)
      onReset(user)
    })
  }

  function goBack() {
    setError(null)
    if (step === 'reset') setStep('email')
    else onBack()
  }

  return (
    <div className="auth-screen">
      <div className="glow" aria-hidden="true" />
      <div className="glass auth-card">
        <button type="button" className="link back" onClick={goBack}>
          <ArrowLeft size={15} aria-hidden="true" /> Back
        </button>
        <h1 className="brand-lockup">
          <Logo size={44} />
          <span className="brand">HealAura</span>
        </h1>

        {step === 'email' && (
          <form onSubmit={sendCode} className="stack">
            <p className="muted center">
              Forgot your password? Enter your account's email and we'll send you a code to choose a new one.
            </p>
            <label className="field">
              <span>Email</span>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="email"
                required
              />
            </label>
            <button type="submit" className="primary" disabled={busy || !email.trim()}>
              {busy ? 'Sending…' : 'Send code'}
            </button>
          </form>
        )}

        {step === 'reset' && (
          <form onSubmit={savePassword} className="stack">
            <p className="muted center">
              <MailCheck size={16} aria-hidden="true" className="inline-icon" /> If <strong>{email}</strong> has an
              account, a code is on its way. It expires in 10 minutes. Check spam too.
            </p>
            {devDelivery && (
              <p className="notice">
                Email isn't set up on this server yet, so the code was written to the backend log.
              </p>
            )}
            <label className="field">
              <span>Reset code</span>
              <input
                className="code-input"
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="000000"
                required
              />
            </label>
            <label className="field">
              <span>New password</span>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="new-password"
                minLength={8}
                required
              />
            </label>
            <label className="field">
              <span>Confirm new password</span>
              <input
                type="password"
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
                autoComplete="new-password"
                minLength={8}
                required
              />
            </label>
            <button type="submit" className="primary" disabled={busy || code.length !== 6}>
              {busy ? 'Saving…' : 'Save new password'}
            </button>
            <button
              type="button"
              className="link center"
              disabled={busy || resendIn > 0}
              onClick={() => sendCode()}
            >
              {resendIn > 0 ? `Resend code in ${resendIn}s` : 'Resend code'}
            </button>
          </form>
        )}

        {error && <p className="error">{error}</p>}
      </div>
    </div>
  )
}
