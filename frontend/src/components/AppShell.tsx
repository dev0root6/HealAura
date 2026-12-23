import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import {
  Bell,
  BookHeart,
  ChartSpline,
  Heart,
  HeartHandshake,
  LayoutGrid,
  Leaf,
  LogOut,
  MapPin,
  UserRound,
  MessageCircleHeart,
  Users,
  Volume2,
  VolumeX,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { getEntries, getMessages, getSafetyPlan } from '../api'
import type { ChatMode, Entry, EntryResponse, Message, User } from '../api'
import CalmTools from './CalmTools'
import Checkins from './Checkins'
import ReportQueue from './ReportQueue'
import SafetyPlan from './SafetyPlan'
import Conversation from './Conversation'
import Trends from './Trends'
import DailyLife from './DailyLife'
import ProfileSetup from './ProfileSetup'
import EntryInput from './EntryInput'
import ReminderList from './ReminderList'
import Friends from './Friends'
import Counsellors from './Counsellors'
import Community from './Community'
import AccountSheet from './AccountSheet'
import Sheet from './Sheet'
import VoiceSelect from './VoiceSelect'
import { useBack } from '../hooks/useBack'
import { useKeyboardOpen, usePhone } from '../hooks/usePhone'
import { useVoiceReply } from '../hooks/useVoiceReply'
import Logo from './Logo'
import ThemeToggle from './ThemeToggle'
import { googleNotice } from '../google'
import { keepPlan } from '../offlinePlan'

// Loaded when opened: the map library is only needed there.
const Places = lazy(() => import('./Places'))

type Tab = 'ai' | 'day' | 'places' | 'trends' | 'calm' | 'community' | 'counsellors' | 'friends'

/** The phone's bottom bar; the other screens are under More. */
const BAR: Partial<Record<Tab, string>> = { ai: 'Talk', day: 'Diary', calm: 'Calm', trends: 'Trends' }

const MODE_KEY = 'healaura:chat-mode'

function readMode(): ChatMode {
  try {
    return localStorage.getItem(MODE_KEY) === 'long' ? 'long' : 'short'
  } catch {
    return 'short'
  }
}

interface AppShellProps {
  user: User
  onLogout: () => void
  onUserChange: (user: User) => void
  /** What came back from Google's page, if the person has just been there. */
  googleResult: string | null
}

const SETUP_SNOOZE_KEY = 'healaura:setup-snoozed'

function setupSnoozed(): boolean {
  try {
    return sessionStorage.getItem(SETUP_SNOOZE_KEY) === '1'
  } catch {
    return false
  }
}

export default function AppShell({ user, onLogout, onUserChange, googleResult }: AppShellProps) {
  const tabs: { id: Tab; label: string; icon: LucideIcon }[] = [
    { id: 'ai', label: 'Talk with AI', icon: MessageCircleHeart },
    { id: 'day', label: 'Daily life', icon: BookHeart },
    { id: 'places', label: 'My places', icon: MapPin },
    { id: 'trends', label: 'My trends', icon: ChartSpline },
    { id: 'calm', label: 'Calm', icon: Leaf },
    { id: 'community', label: 'Community', icon: Users },
    { id: 'counsellors', label: 'Counsellors', icon: HeartHandshake },
    { id: 'friends', label: 'Close friends', icon: Heart },
  ]

  const [tab, setTab] = useState<Tab>('ai')
  const phone = usePhone()
  const keyboardOpen = useKeyboardOpen()
  const [sheet, setSheet] = useState<'more' | 'account' | 'reminders' | null>(null)
  // On a phone, Back returns to the chat first, and leaves the app from there.
  useBack(phone && tab !== 'ai', () => setTab('ai'))
  const [entries, setEntries] = useState<Entry[]>([])
  const [messages, setMessages] = useState<Message[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [eventsKey, setEventsKey] = useState(0)
  const voice = useVoiceReply()
  const [chatMode, setChatMode] = useState<ChatMode>(readMode)
  const chatScrollRef = useRef<HTMLDivElement>(null)
  const chatPanelRef = useRef<HTMLElement>(null)

  // Fit the chat panel to the space left below it on screen, so the input is
  // always fully visible (the header and banners wrap differently per device).
  useEffect(() => {
    if (tab !== 'ai' || phone) return
    const panel = chatPanelRef.current
    const fit = () => {
      const el = chatPanelRef.current
      if (!el) return
      const top = el.getBoundingClientRect().top + window.scrollY
      el.style.height = `${Math.max(380, window.innerHeight - top - 12)}px`
    }
    fit()
    window.addEventListener('resize', fit)
    const ro = new ResizeObserver(fit)
    ro.observe(document.body)
    return () => {
      window.removeEventListener('resize', fit)
      ro.disconnect()
      if (panel) panel.style.height = ''
    }
  }, [tab, phone, user.setup_complete])

  // Keep the newest message in view: on first load, on each new turn, and when
  // coming back to the chat tab.
  useEffect(() => {
    const el = chatScrollRef.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: messages.length > 2 ? 'smooth' : 'auto' })
  }, [messages.length, tab])

  // A question from HealAura takes room from the chat: keep the newest message in view then too.
  useEffect(() => {
    const el = chatScrollRef.current
    if (!el) return
    let height = el.clientHeight
    const ro = new ResizeObserver(() => {
      if (el.clientHeight < height) el.scrollTo({ top: el.scrollHeight })
      height = el.clientHeight
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [tab])
  // Accounts that haven't finished setup (older accounts, or skipped) are asked once per session.
  const [profileOpen, setProfileOpen] = useState(() => !user.setup_complete && !setupSnoozed())

  const [notice, setNotice] = useState(() => googleNotice(googleResult))

  function closeProfile() {
    setProfileOpen(false)
    if (!user.setup_complete) {
      try {
        sessionStorage.setItem(SETUP_SNOOZE_KEY, '1')
      } catch {
        /* will ask again next load */
      }
    }
  }

  useBack(phone && profileOpen, closeProfile)

  const refresh = useCallback(async () => {
    try {
      const [loadedMessages, loadedEntries] = await Promise.all([getMessages(), getEntries()])
      setMessages(loadedMessages)
      setEntries(loadedEntries)
      setLoadError(null)
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    refresh()
  }, [refresh])

  // Keep the safety plan on this device from the start, not only after it was opened.
  useEffect(() => {
    getSafetyPlan()
      .then(keepPlan)
      .catch(() => {
        /* keep whatever copy is here */
      })
  }, [])

  function handleSubmitted(response: EntryResponse, rawText: string, options: { live?: boolean; silent?: boolean } = {}) {
    const userTurn: Message = {
      id: response.entries[0]?.message_id ?? `local-${response.reply.id}`,
      role: 'user',
      content: rawText,
      kind: 'entry',
      needs_support: false,
      crisis: false,
      language_code: response.reply.language_code,
      created_at: response.reply.created_at,
    }
    // A tapped answer in Live talk has no words of its own to show.
    setMessages((prev) => [...prev, ...(rawText ? [userTurn] : []), response.reply])
    setEntries((prev) => [...prev, ...response.entries])
    setEventsKey((k) => k + 1)
    if (options.silent) return
    // Live talk always speaks the reply, and waits for it before listening again.
    return voice.play(response.reply, { force: options.live })
  }

  function changeMode(next: ChatMode) {
    setChatMode(next)
    try {
      localStorage.setItem(MODE_KEY, next)
    } catch {
      /* preference just won't persist */
    }
  }

  function handleUpdated(updated: Entry) {
    setEntries((prev) => prev.map((e) => (e.id === updated.id ? updated : e)))
    setEventsKey((k) => k + 1)
  }

  function handleSuggestion(message: Message) {
    setMessages((prev) => [...prev, message])
    voice.play(message)
  }

  return (
    <div className={`app${phone ? ' phone' : ''}${keyboardOpen ? ' typing' : ''}`}>
      <div className="glow" aria-hidden="true" />
      {phone ? (
        <header className="topbar">
          {tab === 'ai' ? (
            <h1 className="brand-lockup">
              <Logo size={30} />
              HealAura
            </h1>
          ) : (
            <h1>{tabs.find((t) => t.id === tab)?.label}</h1>
          )}
          {tab === 'ai' && (
            <button type="button" className="icon-btn" onClick={() => setSheet('reminders')} aria-label="Reminders">
              <Bell size={22} />
            </button>
          )}
          <button type="button" className="avatar" onClick={() => setSheet('account')} aria-label="Account and settings">
            {(user.preferred_name || user.username).slice(0, 1).toUpperCase()}
          </button>
        </header>
      ) : (
        <header>
          <div>
            <h1 className="brand-lockup">
              <Logo size={40} />
              HealAura
            </h1>
            <p className="subtitle">Hi, {user.preferred_name || user.username} · a softer place to land</p>
          </div>
          <div className="header-actions">
            <ThemeToggle />
            {tab === 'ai' && (
              <>
                <button
                  type="button"
                  className={`voice-toggle${voice.enabled ? ' on' : ''}`}
                  onClick={voice.toggle}
                  aria-pressed={voice.enabled}
                >
                  {voice.enabled ? (
                    <Volume2 size={16} aria-hidden="true" />
                  ) : (
                    <VolumeX size={16} aria-hidden="true" />
                  )}
                  {voice.enabled ? 'Voice on' : 'Voice off'}
                </button>
                {voice.enabled && voice.voices.length > 0 && (
                  <VoiceSelect voice={voice.voice} voices={voice.voices} onChange={voice.setVoice} />
                )}
              </>
            )}
            <button type="button" className="voice-toggle" onClick={() => setProfileOpen(true)}>
              <UserRound size={16} aria-hidden="true" />
              Profile
            </button>
            <button type="button" className="voice-toggle" onClick={onLogout}>
              <LogOut size={16} aria-hidden="true" />
              Sign out
            </button>
          </div>
        </header>
      )}

      {notice && (
        <div className="setup-banner glass" role="status">
          <span>{notice}</span>
          <button type="button" className="ghost" onClick={() => setNotice(null)}>
            Got it
          </button>
        </div>
      )}
      {!user.setup_complete && !profileOpen && (
        <div className="setup-banner glass" role="status">
          <span>
            <strong>Finish setting up your account:</strong> add your email, the language you speak
            and your interests.
          </span>
          <button type="button" className="primary" onClick={() => setProfileOpen(true)}>
            Set up now
          </button>
        </div>
      )}
      {profileOpen && (
        <ProfileSetup
          user={user}
          onboarding={!user.setup_complete}
          onSaved={(u) => {
            onUserChange(u)
            setProfileOpen(false)
          }}
          onClose={closeProfile}
        />
      )}

      {!phone && (
        <nav className="tabs glass" role="tablist">
          {tabs.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              aria-label={t.label}
              title={t.label}
              className={`tab${tab === t.id ? ' active' : ''}`}
              onClick={() => setTab(t.id)}
            >
              <t.icon className="tab-icon" size={18} aria-hidden="true" />
              <span className="tab-label">{t.label}</span>
            </button>
          ))}
        </nav>
      )}

      <main key={tab} className={tab === 'ai' || tab === 'community' ? 'fill' : undefined}>
        {tab === 'ai' && (
          <>
            {/* The chat scrolls inside this panel; the input stays pinned at its bottom. */}
            <section className="chat-panel" ref={chatPanelRef}>
              {!phone && (
              <div className="chat-head">
                <h2>Today</h2>
                <div className="chat-options" role="radiogroup" aria-label="Reply style">
              <span className="muted small">Replies:</span>
              {(
                [
                  ['short', 'Short', 'A few words, mostly listening'],
                  ['long', 'Conversation', 'Talks back and asks you questions'],
                ] as const
              ).map(([id, label, hint]) => (
                <button
                  key={id}
                  type="button"
                  role="radio"
                  aria-checked={chatMode === id}
                  className={`chip${chatMode === id ? ' active' : ''}`}
                  onClick={() => changeMode(id)}
                  title={hint}
                >
                  {label}
                </button>
              ))}
                </div>
              </div>
              )}
              <div className="chat-scroll" ref={chatScrollRef}>
                {loadError && <p className="error">Could not load today: {loadError}</p>}
                <Conversation
                  messages={messages}
                  entries={entries}
                  busy={loading}
                  onUpdated={handleUpdated}
                  onSuggestion={handleSuggestion}
                  onOpenTab={setTab}
                />
              </div>
              <Checkins refreshKey={eventsKey} />
              <EntryInput mode={chatMode} onSubmitted={handleSubmitted} />
            </section>
            {!phone && (
              <section>
                <h2>Reminders</h2>
                <ReminderList refreshKey={eventsKey} />
              </section>
            )}
          </>
        )}
        {tab === 'day' && <DailyLife onWrite={() => setTab('ai')} />}
        {tab === 'places' && (
          <Suspense fallback={<p className="muted">Loading…</p>}>
            <Places />
          </Suspense>
        )}
        {tab === 'trends' && <Trends />}
        {tab === 'calm' && (
          <div className="stack">
            <CalmTools />
            <SafetyPlan />
          </div>
        )}
        {tab === 'community' && (
          <>
            {user.is_admin && <ReportQueue />}
            <Community />
          </>
        )}
        {tab === 'counsellors' && <Counsellors />}
        {tab === 'friends' && <Friends />}
      </main>

      {phone && !keyboardOpen && (
        <nav className="bottom-nav" aria-label="Main">
          {tabs
            .filter((t) => BAR[t.id])
            .map((t) => (
              <button key={t.id} type="button" aria-current={tab === t.id ? 'page' : undefined} onClick={() => setTab(t.id)}>
                <span className="nav-pill">
                  <t.icon size={22} aria-hidden="true" />
                </span>
                {BAR[t.id]}
              </button>
            ))}
          <button type="button" aria-current={BAR[tab] ? undefined : 'page'} onClick={() => setSheet('more')}>
            <span className="nav-pill">
              <LayoutGrid size={22} aria-hidden="true" />
            </span>
            More
          </button>
        </nav>
      )}
      {phone && sheet === 'more' && (
        <Sheet title="More" onClose={() => setSheet(null)}>
          <div className="more-grid">
            {tabs
              .filter((t) => !BAR[t.id])
              .map((t) => (
                <button
                  key={t.id}
                  type="button"
                  aria-current={tab === t.id ? 'page' : undefined}
                  onClick={() => {
                    setTab(t.id)
                    setSheet(null)
                  }}
                >
                  <t.icon size={24} aria-hidden="true" />
                  {t.label}
                </button>
              ))}
          </div>
        </Sheet>
      )}
      {phone && sheet === 'reminders' && (
        <Sheet title="Reminders" onClose={() => setSheet(null)}>
          <ReminderList refreshKey={eventsKey} />
        </Sheet>
      )}
      {phone && sheet === 'account' && (
        <AccountSheet
          user={user}
          voice={voice}
          chatMode={chatMode}
          onChatMode={changeMode}
          onProfile={() => {
            setSheet(null)
            setProfileOpen(true)
          }}
          onLogout={onLogout}
          onClose={() => setSheet(null)}
        />
      )}
    </div>
  )
}
