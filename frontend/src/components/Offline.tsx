import CalmTools from './CalmTools'
import Logo from './Logo'
import { PlanView } from './SafetyPlan'
import { keptPlan } from '../offlinePlan'

/** Shown when HealAura can't be reached: what helps in a hard moment still works. */
export default function Offline() {
  return (
    <div className="app">
      <header>
        <h1 className="brand-lockup">
          <Logo size={40} />
          HealAura
        </h1>
        <button type="button" className="ghost" onClick={() => window.location.reload()}>
          Try again
        </button>
      </header>
      <main className="stack">
        <p>HealAura can’t be reached right now. Your plan and these exercises still work.</p>
        <div className="glass panel">
          <h3>My safety plan</h3>
          <PlanView plan={keptPlan()} />
        </div>
        <CalmTools />
      </main>
    </div>
  )
}
