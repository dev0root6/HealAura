import { useEffect, useState } from 'react'
import { Pencil, Phone, Plus, Trash2 } from 'lucide-react'
import { getSafetyPlan, saveSafetyPlan } from '../api'
import type { SafetyPlan as Plan } from '../api'
import { HELPLINES } from '../helplines'
import { keepPlan, keptPlan } from '../offlinePlan'

const EMPTY: Plan = { signs: [], steps: [], people: [], reasons: [] }
const LIMIT = 10

const LISTS = [
  { key: 'signs', title: 'Signs I’m getting overwhelmed', example: 'I stop replying to messages' },
  { key: 'steps', title: 'Things that help me', example: 'Walk around the block with music' },
  { key: 'reasons', title: 'What matters to me', example: 'My sister' },
] as const

function dial(phone: string): string {
  return `tel:${phone.replace(/[^0-9+]/g, '')}`
}

/** The plan to read in a hard moment: large, plain, tap to call. */
export function PlanView({ plan }: { plan: Plan | null }) {
  return (
    <>
      {plan &&
        LISTS.map(
          (l) =>
            plan[l.key].length > 0 && (
              <div key={l.key} className="plan-part">
                <h4>{l.title}</h4>
                <ul>
                  {plan[l.key].map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
              </div>
            ),
        )}
      {plan && plan.people.length > 0 && (
        <div className="plan-part">
          <h4>People I can call</h4>
          <ul className="plan-calls">
            {plan.people.map((p, i) => (
              <li key={i}>
                {p.phone ? (
                  <a className="chip" href={dial(p.phone)}>
                    <Phone size={15} aria-hidden="true" /> {p.name} · {p.phone}
                  </a>
                ) : (
                  p.name
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="plan-part">
        <h4>Helplines, free and confidential</h4>
        <ul className="plan-calls">
          {HELPLINES.map((h) => (
            <li key={h.tel}>
              <a className="chip" href={dial(h.tel)}>
                <Phone size={15} aria-hidden="true" /> {h.name} · {h.tel}
              </a>
            </li>
          ))}
        </ul>
      </div>
    </>
  )
}

function PlanEditor({ plan, onSaved, onCancel }: { plan: Plan; onSaved: (p: Plan) => void; onCancel: () => void }) {
  const [draft, setDraft] = useState<Plan>(plan)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      onSaved(await saveSafetyPlan({ ...draft, people: draft.people.filter((p) => p.name.trim()) }))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault()
        save()
      }}
    >
      {LISTS.map((l) => {
        const lines = draft[l.key]
        const change = (next: string[]) => setDraft({ ...draft, [l.key]: next })
        return (
          <fieldset key={l.key} className="plan-edit">
            <legend>{l.title}</legend>
            {lines.map((line, i) => (
              <div key={i} className="inline-add">
                <input
                  value={line}
                  maxLength={200}
                  placeholder={l.example}
                  aria-label={`${l.title}, ${i + 1}`}
                  onChange={(e) => change(lines.map((x, j) => (j === i ? e.target.value : x)))}
                />
                <button type="button" className="icon-btn" aria-label="Remove" onClick={() => change(lines.filter((_, j) => j !== i))}>
                  <Trash2 size={16} />
                </button>
              </div>
            ))}
            {lines.length < LIMIT && (
              <button type="button" className="link small" onClick={() => change([...lines, ''])}>
                <Plus size={13} aria-hidden="true" className="inline-icon" /> Add
              </button>
            )}
          </fieldset>
        )
      })}
      <fieldset className="plan-edit">
        <legend>People I can call</legend>
        {draft.people.map((p, i) => {
          const change = (part: Partial<typeof p>) =>
            setDraft({ ...draft, people: draft.people.map((x, j) => (j === i ? { ...x, ...part } : x)) })
          return (
            <div key={i} className="inline-add">
              <input value={p.name} maxLength={60} placeholder="Name" aria-label={`Person ${i + 1}, name`} onChange={(e) => change({ name: e.target.value })} />
              <input
                type="tel"
                value={p.phone}
                maxLength={20}
                placeholder="Phone"
                aria-label={`Person ${i + 1}, phone`}
                onChange={(e) => change({ phone: e.target.value.replace(/[^0-9+\-() ]/g, '') })}
              />
              <button type="button" className="icon-btn" aria-label="Remove" onClick={() => setDraft({ ...draft, people: draft.people.filter((_, j) => j !== i) })}>
                <Trash2 size={16} />
              </button>
            </div>
          )
        })}
        {draft.people.length < LIMIT && (
          <button type="button" className="link small" onClick={() => setDraft({ ...draft, people: [...draft.people, { name: '', phone: '' }] })}>
            <Plus size={13} aria-hidden="true" className="inline-icon" /> Add
          </button>
        )}
      </fieldset>
      {error && <p className="error">{error}</p>}
      <div className="checkin-actions">
        <button type="submit" className="primary" disabled={busy}>
          {busy ? 'Saving…' : 'Save my plan'}
        </button>
        <button type="button" className="ghost" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
}

export default function SafetyPlan() {
  const [plan, setPlan] = useState<Plan | null>(keptPlan)
  const [loaded, setLoaded] = useState(false)
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getSafetyPlan()
      .then((p) => {
        setPlan(p)
        keepPlan(p)
        setLoaded(true)
      })
      .catch((err) => setError(err instanceof Error ? err.message : String(err)))
  }, [])

  return (
    <div className="glass panel">
      <div className="plan-head">
        <h3>My safety plan</h3>
        {loaded && !editing && (
          <button type="button" className="ghost" onClick={() => setEditing(true)}>
            <Pencil size={14} aria-hidden="true" className="inline-icon" /> {plan ? 'Edit' : 'Make my plan'}
          </button>
        )}
      </div>
      <p className="muted small">
        Written by you on an okay day, for the hard ones. A copy stays on this device so it opens without internet, until
        you sign out.
      </p>
      {error && <p className="error">Could not load your saved plan: {error}</p>}
      {editing ? (
        <PlanEditor
          plan={plan ?? { ...EMPTY, signs: [''], steps: [''], people: [{ name: '', phone: '' }] }}
          onSaved={(p) => {
            setPlan(p)
            keepPlan(p)
            setEditing(false)
          }}
          onCancel={() => setEditing(false)}
        />
      ) : (
        <PlanView plan={plan} />
      )}
    </div>
  )
}
