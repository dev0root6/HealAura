import type { SafetyPlan } from './api'

// A copy of the safety plan on this device, so it opens without internet.
// Removed on sign-out.
const KEY = 'healaura:safety-plan'

export function keepPlan(plan: SafetyPlan | null): void {
  try {
    if (plan) localStorage.setItem(KEY, JSON.stringify(plan))
    else localStorage.removeItem(KEY)
  } catch {
    /* no storage: the plan just won't open offline */
  }
}

export function keptPlan(): SafetyPlan | null {
  try {
    const saved = localStorage.getItem(KEY)
    return saved ? (JSON.parse(saved) as SafetyPlan) : null
  } catch {
    return null
  }
}
