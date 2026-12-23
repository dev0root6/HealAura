import { AudioLines, Mic, MicOff, PhoneOff, SendHorizontal, Square } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { answerLive, submitAudio, submitEntry, submitLive } from '../api'
import type { ChatMode, EntryResponse, LiveAction } from '../api'
import { useBack } from '../hooks/useBack'
import { useLiveVoice } from '../hooks/useLiveVoice'
import { usePhone } from '../hooks/usePhone'
import { useRecorder } from '../hooks/useRecorder'
import Aura from './Aura'
import LiveCard from './LiveCard'

interface EntryInputProps {
  mode: ChatMode
  /** Show the turn and reply; resolves when any spoken reply has finished. */
  onSubmitted: (response: EntryResponse, rawText: string, options?: { live?: boolean; silent?: boolean }) => Promise<void> | void
}

const LIVE_LABEL: Record<string, string> = {
  starting: 'Starting the mic…',
  listening: 'Listening… just talk. A 2-second pause sends it.',
  hearing: "I'm listening…",
  thinking: 'Thinking…',
  speaking: 'Speaking…',
}

function liveLabel(state: string, muted: boolean): string {
  if (muted && state === 'listening') return 'Mic is off. Tap Unmute to talk.'
  if (muted && state === 'hearing') return 'Mic is off. Sending what you said…'
  return LIVE_LABEL[state] ?? ''
}

export default function EntryInput({ mode, onSubmitted }: EntryInputProps) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [action, setAction] = useState<LiveAction | null>(null)
  const [answering, setAnswering] = useState(false)
  const recorder = useRecorder()
  const phone = usePhone()
  const live = useLiveVoice({
    onUtterance: async (blob, setPhase) => {
      const response = await submitLive(blob, mode)
      setAction(response.action)
      setPhase('speaking')
      await onSubmitted(response, response.transcript, { live: true })
    },
  })

  useBack(phone && live.active, live.stop)

  async function startLive() {
    setAction(null)
    await live.start()
  }

  async function answer(save: boolean) {
    if (answering) return
    setAnswering(true)
    setError(null)
    try {
      const response = await answerLive(save)
      setAction(response.action)
      // Not spoken: the mic is open here and would hear it.
      await onSubmitted(response, '', { silent: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setAnswering(false)
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    const raw = text.trim()
    if (!raw || busy) return
    setBusy(true)
    setError(null)
    try {
      const response = await submitEntry(raw, mode)
      await onSubmitted(response, raw)
      setText('')
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  async function handleMic() {
    if (busy) return
    if (!recorder.recording) {
      await recorder.start()
      return
    }

    const blob = await recorder.stop()
    if (!blob) return
    setBusy(true)
    setError(null)
    try {
      const response = await submitAudio(blob, mode)
      await onSubmitted(response, response.transcript)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} className={`entry-input${live.active ? ' talking' : ''}${text.trim() ? ' has-text' : ''}`}>
      {live.active ? (
        <div className="live-panel">
          <Aura state={live.muted && live.state === 'listening' ? 'off' : live.state} level={live.level} />
          <p className="live-label" role="status">
            {liveLabel(live.state, live.muted)}
          </p>
          {!action && (
            <p className="muted small live-hints">
              Try “Remind me about my interview tomorrow at 10”, “Save Marina Beach as a best place” or “How was my week?”
            </p>
          )}
        </div>
      ) : (
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={phone ? 'How did your day go?' : 'How did your day go? (English / Tamil / Hindi / Tanglish / Hinglish)'}
          aria-label="Tell HealAura about your day"
          rows={phone ? 1 : 3}
          disabled={busy || recorder.recording}
        />
      )}
      {action && (
        <LiveCard
          action={action}
          busy={answering || live.state === 'thinking'}
          onAnswer={answer}
          onClose={() => setAction(null)}
        />
      )}
      <div className="input-actions">
        {live.active && (
          <button
            type="button"
            className={`mic mute${live.muted ? ' muted-on' : ''}`}
            onClick={live.toggleMute}
            disabled={live.state === 'starting'}
            aria-pressed={live.muted}
            aria-label="Mute mic"
          >
            {live.muted ? <MicOff size={16} aria-hidden="true" /> : <Mic size={16} aria-hidden="true" />}
            {live.muted ? 'Unmute' : 'Mute'}
          </button>
        )}
        {live.supported && (
          <button
            type="button"
            className={`mic live${live.active ? ' recording' : ''}`}
            onClick={live.active ? live.stop : startLive}
            disabled={busy || recorder.recording}
            aria-pressed={live.active}
            title="Hands-free: talk naturally, pause for 2 seconds and HealAura answers"
          >
            {live.active ? (
              <>
                <PhoneOff size={15} aria-hidden="true" /> End live talk
              </>
            ) : (
              <>
                <AudioLines size={16} aria-hidden="true" /> {phone ? 'Live' : 'Live talk'}
              </>
            )}
          </button>
        )}
        {recorder.supported && !live.active && (
          <button
            type="button"
            className={`mic record${recorder.recording ? ' recording' : ''}`}
            onClick={handleMic}
            disabled={busy}
            aria-label={recorder.recording ? 'Stop recording' : 'Record your entry'}
            aria-pressed={recorder.recording}
          >
            {recorder.recording ? (
              <>
                <Square size={14} aria-hidden="true" /> {!phone && 'Stop'}
              </>
            ) : (
              <>
                <Mic size={phone ? 21 : 16} aria-hidden="true" /> {!phone && 'Talk'}
              </>
            )}
          </button>
        )}
        {!live.active && (
          <button type="submit" disabled={busy || recorder.recording || !text.trim()} aria-label={phone ? 'Send' : undefined}>
            {phone ? <SendHorizontal size={20} aria-hidden="true" /> : busy ? 'Listening…' : 'Tell'}
          </button>
        )}
      </div>
      {phone && busy && (
        <p className="muted small" role="status">
          Listening…
        </p>
      )}
      {recorder.recording && <p className="muted recording-hint">Recording… tap stop when done.</p>}
      {live.active && (
        <p className="muted small live-privacy">
          Sarvam turns your voice into text and back. If it isn't responding, ElevenLabs does it instead.
        </p>
      )}
      {(error || recorder.error || live.error) && (
        <p className="error">{error ?? recorder.error ?? live.error}</p>
      )}
    </form>
  )
}
