import { keepPlan } from './offlinePlan'

export interface Entry {
  id: string
  raw_text: string
  segment_text: string
  entry_type: string
  sentiment: string
  event_date: string | null
  event_time: string | null
  person: string | null
  ai_confidence: number | null
  user_confirmed: number
  corrected_type: string | null
  corrected_sentiment: string | null
  alert_sent: boolean
  is_fallback: boolean
  message_id: string | null
  /** When the email reminder for this event went out, if it has. */
  reminder_sent_at: string | null
  /** Short name shown instead of the journal text, once edited or added by voice. */
  event_title: string | null
  /** When this version was put in Google Calendar; null if it isn't there. */
  calendar_synced_at: string | null
  /** Opens this event in Google Calendar. */
  calendar_link: string | null
  /** What it was about; null on entries from before topics existed. */
  topic: string | null
  /** Read the way the person corrected a similar line before. */
  learned: boolean
  created_at: string
}

const BASE = ''

const TOKEN_KEY = 'healaura_token'

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* storage unavailable — stay in-memory only */
  }
}

/** Thrown on a 401 so the UI can bounce the user back to the login screen. */
export class AuthError extends Error {}

function authHeaders(): Record<string, string> {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...authHeaders(), ...(init?.headers ?? {}) },
    ...init,
  })
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`
    try {
      const body = await resp.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* ignore non-JSON errors */
    }
    if (resp.status === 401) throw new AuthError(detail)
    throw new Error(detail)
  }
  return resp.json() as Promise<T>
}

export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  kind: string
  needs_support: boolean
  /** Explicit self-harm / suicide disclosure: show crisis resources now. */
  crisis: boolean
  language_code: string | null
  created_at: string
}

export interface EntryResponse {
  entries: Entry[]
  reply: Message
}

export interface AudioEntryResponse extends EntryResponse {
  transcript: string
}

/** "short": a few-word listening reply. "long": a real conversation with follow-up questions. */
export type ChatMode = 'short' | 'long'

export async function submitEntry(rawText: string, mode: ChatMode = 'short'): Promise<EntryResponse> {
  return request<EntryResponse>(`${BASE}/entries`, {
    method: 'POST',
    body: JSON.stringify({ raw_text: rawText, mode }),
  })
}

export async function getMessages(date?: string): Promise<Message[]> {
  const params = date ? `?date=${date}` : ''
  return request<Message[]>(`${BASE}/entries/messages${params}`)
}

export async function askForSuggestion(rawText: string): Promise<Message> {
  return request<Message>(`${BASE}/entries/suggest`, {
    method: 'POST',
    body: JSON.stringify({ raw_text: rawText }),
  })
}

export async function getEntries(date?: string): Promise<Entry[]> {
  const params = date ? `?date=${date}` : ''
  return request<Entry[]>(`${BASE}/entries${params}`)
}
export async function correctEntry(
  id: string,
  correction: { corrected_type?: string; corrected_sentiment?: string; topic?: string },
): Promise<Entry> {
  return request<Entry>(`${BASE}/entries/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(correction),
  })
}

export interface DayTrend {
  day: string
  positive: number
  negative: number
  neutral: number
  mixed: number
  total: number
  negative_share: number | null
  smoothed_negative: number | null
}

export interface Trends {
  days: DayTrend[]
  totals: Record<'positive' | 'negative' | 'neutral' | 'mixed', number>
}

export async function getTrends(days = 30): Promise<Trends> {
  return request<Trends>(`${BASE}/entries/trends?days=${days}`)
}

export async function getEvents(): Promise<Entry[]> {
  return request<Entry[]>(`${BASE}/events`)
}

export type CalendarResult = 'added' | 'off' | 'failed'

export async function suggestEventTitle(id: string): Promise<string> {
  return (await request<{ title: string }>(`${BASE}/events/${id}/title`, { method: 'POST' })).title
}

export async function saveEvent(
  id: string,
  event: { title: string; event_date: string; event_time: string | null; add_to_calendar: boolean },
): Promise<{ event: Entry; calendar: CalendarResult }> {
  return request(`${BASE}/events/${id}`, { method: 'PUT', body: JSON.stringify(event) })
}

export async function removeEvent(id: string): Promise<{ calendar_copy_left: boolean }> {
  return request(`${BASE}/events/${id}`, { method: 'DELETE' })
}

/** What a live-talk turn did, for the card on screen. */
export interface LiveAction {
  kind: 'ask' | 'confirm' | 'saved' | 'cancelled' | 'upcoming' | 'mood'
  title: string | null
  when: string | null
  calendar: CalendarResult | null
  calendar_link: string | null
  can_undo: boolean
  items: { title: string; when: string }[]
  counts: { good: number; hard: number; other: number } | null
  /** Set when this is about a place, not a reminder. */
  place: { area: string | null; list_name: string; on_map: boolean } | null
}

export interface LiveResponse extends AudioEntryResponse {
  action: LiveAction | null
}

export interface Place {
  id: string
  name: string
  area: string | null
  /** Null when the map didn't know the name. */
  lat: number | null
  lon: number | null
  list_name: string
  note: string
  mood: string | null
  created_at: string
}

export async function getPlaces(): Promise<Place[]> {
  return request<Place[]>(`${BASE}/entries/places`)
}

export async function deletePlace(id: string): Promise<void> {
  await request(`${BASE}/entries/places/${id}`, { method: 'DELETE' })
}

/** One hands-free turn. HealAura may also do something: see `action`. */
export async function submitLive(blob: Blob, mode: ChatMode): Promise<LiveResponse> {
  return uploadAudio<LiveResponse>(`${BASE}/entries/live`, blob, mode)
}

/** The Save and Cancel buttons on a live-talk card. */
export async function answerLive(save: boolean): Promise<LiveResponse> {
  return request<LiveResponse>(`${BASE}/entries/live/answer`, { method: 'POST', body: JSON.stringify({ save }) })
}

export async function submitAudio(blob: Blob, mode: ChatMode = 'short'): Promise<AudioEntryResponse> {
  return uploadAudio<AudioEntryResponse>(`${BASE}/entries/audio`, blob, mode)
}

async function uploadAudio<T>(path: string, blob: Blob, mode: ChatMode): Promise<T> {
  const form = new FormData()
  // The extension matters to the API's format sniffing, so keep it in step
  // with whatever MIME type MediaRecorder actually gave us.
  const ext = blob.type.includes('ogg') ? 'ogg' : blob.type.includes('mp4') ? 'mp4' : 'webm'
  form.append('file', blob, `entry.${ext}`)
  form.append('mode', mode)

  const resp = await fetch(path, {
    method: 'POST',
    headers: authHeaders(),
    body: form,
  })
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`
    try {
      const body = await resp.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* ignore non-JSON errors */
    }
    throw new Error(detail)
  }
  return resp.json() as Promise<T>
}

// --- auth ---
export interface User {
  id: string
  username: string
  email: string | null
  /** May review reported community messages. */
  is_admin: boolean
  created_at: string
  preferred_name: string | null
  language: string | null
  interests: string[]
  onboarded_at: string | null
  /** Has a verified email, a language, and has been through profile setup. */
  setup_complete: boolean
}

export interface Language {
  code: string
  label: string
}

export async function getLanguages(): Promise<Language[]> {
  return request<Language[]>(`${BASE}/auth/languages`)
}

export async function updateProfile(profile: {
  preferred_name: string | null
  language: string
  interests: string[]
}): Promise<User> {
  return request<User>(`${BASE}/auth/profile`, { method: 'PUT', body: JSON.stringify(profile) })
}

/** Existing accounts: send a code to the email they want to add. */
export async function startAddEmail(email: string): Promise<{ delivery: 'email' | 'log' }> {
  return request(`${BASE}/auth/email/start`, { method: 'POST', body: JSON.stringify({ email }) })
}

export async function verifyAddEmail(email: string, code: string): Promise<User> {
  return request<User>(`${BASE}/auth/email/verify`, {
    method: 'POST',
    body: JSON.stringify({ email, code }),
  })
}

/** Sign in with a username or the registered email. */
export async function login(login: string, password: string): Promise<{ token: string; user: User }> {
  const res = await request<{ token: string; user: User }>(`${BASE}/auth/login`, {
    method: 'POST',
    body: JSON.stringify({ username: login, password }),
  })
  setToken(res.token)
  return res
}

// --- sign-up: email code -> verify -> username & password ---
export async function startRegistration(
  email: string,
): Promise<{ delivery: 'email' | 'log'; expires_in_minutes: number }> {
  return request(`${BASE}/auth/register/start`, {
    method: 'POST',
    body: JSON.stringify({ email }),
  })
}

export async function verifyRegistration(email: string, code: string): Promise<{ signup_token: string }> {
  return request(`${BASE}/auth/register/verify`, {
    method: 'POST',
    body: JSON.stringify({ email, code }),
  })
}

export async function completeRegistration(
  signupToken: string,
  username: string,
  password: string,
): Promise<{ token: string; user: User }> {
  const res = await request<{ token: string; user: User }>(`${BASE}/auth/register/complete`, {
    method: 'POST',
    body: JSON.stringify({ signup_token: signupToken, username, password }),
  })
  setToken(res.token)
  return res
}

// --- forgot password: email code -> new password ---
export async function requestPasswordReset(
  email: string,
): Promise<{ delivery: 'email' | 'log'; expires_in_minutes: number }> {
  return request(`${BASE}/auth/password/forgot`, { method: 'POST', body: JSON.stringify({ email }) })
}

/** Signs in on success; every other device is signed out. */
export async function resetPassword(
  email: string,
  code: string,
  password: string,
): Promise<{ token: string; user: User }> {
  const res = await request<{ token: string; user: User }>(`${BASE}/auth/password/reset`, {
    method: 'POST',
    body: JSON.stringify({ email, code, password }),
  })
  setToken(res.token)
  return res
}

export async function logout(): Promise<void> {
  try {
    await request(`${BASE}/auth/logout`, { method: 'POST' })
  } catch {
    /* best effort */
  }
  setToken(null)
  keepPlan(null)
}

export async function fetchMe(): Promise<User> {
  return request<User>(`${BASE}/auth/me`)
}

// --- Google: sign-in, and optional Calendar and Drive ---
export type GoogleFeature = 'calendar' | 'calendar_read' | 'drive'
export type BackupEvery = 'daily' | 'weekly' | 'monthly'
export type RoutineKind = 'checkin' | 'breathe' | 'winddown'
export type Routines = Partial<Record<RoutineKind, { time: string; weekdays_only: boolean }>>

export interface GoogleConnection {
  enabled: boolean
  email: string | null
  /** Google ended the access; the person has to allow it again. */
  needs_reconnect: boolean
  calendar: boolean
  calendar_read: boolean
  drive: boolean
  routines: Routines
  backup: { every: BackupEvery | null; last_at: string | null; problem: 'failed' | 'reconnect' | null }
}

export async function googleEnabled(): Promise<boolean> {
  return (await request<{ enabled: boolean }>(`${BASE}/auth/google/status`)).enabled
}

/** Leaves the app for Google's own page, which returns here when done. */
export async function goToGoogle(purpose: 'login' | GoogleFeature): Promise<void> {
  const { url } = await request<{ url: string }>(`${BASE}/auth/google/start`, {
    method: 'POST',
    body: JSON.stringify({ purpose }),
  })
  window.location.assign(url)
}

export async function finishGoogleSignIn(code: string): Promise<User> {
  const res = await request<{ token: string; user: User }>(`${BASE}/auth/google/finish`, {
    method: 'POST',
    body: JSON.stringify({ code }),
  })
  setToken(res.token)
  return res.user
}

export async function getGoogleConnection(): Promise<GoogleConnection> {
  return request<GoogleConnection>(`${BASE}/auth/google/connection`)
}

export async function disconnectGoogle(): Promise<void> {
  await request(`${BASE}/auth/google/connection`, { method: 'DELETE' })
}

export async function setRoutine(kind: RoutineKind, at: string | null, weekdaysOnly: boolean): Promise<Routines> {
  return request<Routines>(`${BASE}/auth/google/routines`, {
    method: 'PUT',
    body: JSON.stringify({ kind, at, weekdays_only: weekdaysOnly }),
  })
}

/** Automatic diary backup to Drive; null turns it off. */
export async function setBackup(every: BackupEvery | null): Promise<void> {
  await request(`${BASE}/auth/google/backup`, { method: 'PUT', body: JSON.stringify({ every }) })
}

export async function saveDiaryToDrive(): Promise<{ url: string; pages: number }> {
  return request(`${BASE}/auth/google/diary`, { method: 'POST' })
}

// --- close friends ---
export interface Friend {
  id: string
  name: string
  email: string
  created_at: string
}

export async function listFriends(): Promise<Friend[]> {
  return request<Friend[]>(`${BASE}/friends`)
}

export async function addFriend(name: string, email: string): Promise<Friend> {
  return request<Friend>(`${BASE}/friends`, {
    method: 'POST',
    body: JSON.stringify({ name, email }),
  })
}

export async function deleteFriend(id: string): Promise<void> {
  await request(`${BASE}/friends/${id}`, { method: 'DELETE' })
}

export interface AlertRecord {
  reason: 'crisis' | 'sustained' | 'test'
  friends_sent: number
  friends_failed: number
  self_sent: boolean
  created_at: string
}

export interface AlertStatus {
  email_configured: boolean
  cooldown_hours: number
  next_allowed_at: string | null
  alerts: AlertRecord[]
}

export async function getAlertStatus(): Promise<AlertStatus> {
  return request<AlertStatus>(`${BASE}/friends/alerts`)
}

export async function sendTestAlert(): Promise<void> {
  await request(`${BASE}/friends/test-alert`, { method: 'POST' })
}

// --- counsellors ---
export interface Counsellor {
  name: string
  title: string
  languages: string[]
  phone: string
  email: string
  available: string
}

export async function getCounsellors(): Promise<Counsellor[]> {
  return request<Counsellor[]>(`${BASE}/counsellors`)
}

// --- community (channels) ---
export interface Channel {
  id: string
  slug: string
  name: string
  description: string
  is_default: boolean
  created_at: string
  last_message_at: string | null
  message_count: number
}

export interface CommunityMessage {
  id: string
  channel_id: string | null
  handle: string
  content: string
  /** Written by one of HealAura's AI companions; always labelled in the UI. */
  is_bot: boolean
  reply_to: string | null
  image_id: string | null
  created_at: string
}

export async function getChannels(): Promise<Channel[]> {
  return request<Channel[]>(`${BASE}/community/channels`)
}

export async function createChannel(name: string, description: string): Promise<Channel> {
  return request<Channel>(`${BASE}/community/channels`, {
    method: 'POST',
    body: JSON.stringify({ name, description }),
  })
}

export async function getChannelMessages(channelId: string): Promise<CommunityMessage[]> {
  return request<CommunityMessage[]>(`${BASE}/community/channels/${channelId}/messages`)
}

export async function postChannelMessage(
  channelId: string,
  content: string,
  imageId: string | null = null,
): Promise<CommunityMessage> {
  const posted = await request<CommunityMessage>(`${BASE}/community/channels/${channelId}/messages`, {
    method: 'POST',
    body: JSON.stringify({ content, image_id: imageId }),
  })
  // Lets HealAura consider a reply, which arrives over the live socket. The server works on it
  // while this request is open; keepalive lets it go out even if the tab is closing.
  void fetch(`${BASE}/community/messages/${posted.id}/ai-reply`, {
    method: 'POST',
    headers: authHeaders(),
    keepalive: true,
  }).catch(() => {})
  return posted
}

export function communityImageUrl(imageId: string): string {
  return `${BASE}/community/images/${imageId}`
}

const MAX_IMAGE_SIDE = 1600 // the server shrinks to this anyway
const MAX_UPLOAD_BYTES = 4 * 1024 * 1024 // Vercel rejects request bodies over 4.5 MB

/** Shrink big photos before upload. Falls back to the original if the browser can't decode it. */
async function shrinkImage(file: File): Promise<Blob> {
  if (file.size <= 1024 * 1024) return file
  try {
    const bitmap = await createImageBitmap(file)
    const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(bitmap.width * scale))
    canvas.height = Math.max(1, Math.round(bitmap.height * scale))
    canvas.getContext('2d')?.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    bitmap.close()
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/webp', 0.9))
    return blob && blob.size < file.size ? blob : file
  } catch {
    return file
  }
}

export async function uploadCommunityImage(file: File): Promise<{ id: string }> {
  const image = await shrinkImage(file)
  if (image.size > MAX_UPLOAD_BYTES) throw new Error('That image is too large to share. Try a smaller one.')
  const form = new FormData()
  form.append('file', image, file.name)
  const resp = await fetch(`${BASE}/community/images`, { method: 'POST', headers: authHeaders(), body: form })
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`
    try {
      const body = await resp.json()
      detail = typeof body.detail === 'string' ? body.detail : detail
    } catch {
      /* ignore */
    }
    throw new Error(detail)
  }
  return resp.json()
}

// --- community alias & mentions ---
export async function getAlias(): Promise<string | null> {
  return (await request<{ alias: string | null }>(`${BASE}/community/alias`)).alias
}

export async function checkAlias(name: string): Promise<{ available: boolean; reason: string | null }> {
  return request(`${BASE}/community/alias/check?name=${encodeURIComponent(name)}`)
}

export async function setAlias(alias: string): Promise<string> {
  return (
    await request<{ alias: string }>(`${BASE}/community/alias`, {
      method: 'PUT',
      body: JSON.stringify({ alias }),
    })
  ).alias
}

export interface Member {
  alias: string
  is_ai: boolean
}

export async function searchMembers(q: string): Promise<Member[]> {
  return request<Member[]>(`${BASE}/community/members?q=${encodeURIComponent(q)}`)
}

/** URL of the live community socket on the same origin (works behind the Vite proxy and tunnels). */
export function communitySocketUrl(): string {
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${window.location.host}/community/ws`
}

/** Fetches spoken audio for a reply. Returns an object URL the caller owns. */
export interface VoiceOption {
  id: string
  label: string
  family: 'Indian' | 'International'
  gender: 'f' | 'm'
  /** False when the engine behind it can't be used right now (e.g. not enabled on the server). */
  available: boolean
}

export async function getVoices(): Promise<VoiceOption[]> {
  return request<VoiceOption[]>(`${BASE}/entries/voices`)
}

export async function speak(
  text: string,
  languageCode: string | null,
  options: { voice?: string; tone?: 'warm' | 'gentle'; live?: boolean } = {},
): Promise<string> {
  const resp = await fetch(`${BASE}/entries/speech`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ text, language_code: languageCode, ...options }),
  })
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
  return URL.createObjectURL(await resp.blob())
}

// --- "Your daily day life" ---
export interface DayPage {
  title: string
  body: string
  mood: string | null
  highlights: string[]
  looking_ahead: string[]
  entry_count: number
  updated_at: string
}

export interface DayResponse {
  date: string
  page: DayPage | null
  /** Days the person wrote anything, newest first (for browsing). */
  days: string[]
}

export async function getDayPage(date?: string, refresh = false): Promise<DayResponse> {
  const params = new URLSearchParams()
  if (date) params.set('date', date)
  if (refresh) params.set('refresh', 'true')
  const qs = params.toString()
  return request<DayResponse>(`${BASE}/entries/day${qs ? `?${qs}` : ''}`)
}

// --- check-ins, topics, the week, the PDF and the safety plan ---

export type Felt = 'positive' | 'mixed' | 'negative'

export interface Checkins {
  /** Friends HealAura is asking to tell; empty when there is no question. */
  friends: string[]
  event: { id: string; title: string; event_date: string } | null
}

export async function getCheckins(): Promise<Checkins> {
  return request<Checkins>(`${BASE}/entries/checkins`)
}

export async function answerFriendAsk(send: boolean): Promise<void> {
  await request(`${BASE}/friends/ask`, { method: 'POST', body: JSON.stringify({ send }) })
}

export async function answerFollowUp(id: string, felt: Felt | null): Promise<{ before: string; after: Felt | null }> {
  return request(`${BASE}/entries/${id}/followup`, { method: 'POST', body: JSON.stringify({ felt }) })
}

export interface Sources {
  heavy_days: number
  other_days: number
  /** Whether there are enough heavy days to say anything. */
  enough: boolean
  needed: number
  topics: { topic: string; label: string; heavy_days: number; other_days: number }[]
  events: { title: string; event_date: string; before: string; after: string }[]
  dreaded: number
  went_better: number
}

export async function getSources(days: number): Promise<Sources> {
  return request<Sources>(`${BASE}/entries/sources?days=${days}`)
}

export interface Week {
  start: string
  end: string
  days_written: number
  very_heavy: boolean
  enough: boolean
  summary: string | null
  wins: string[]
  topics: { label: string; days: number }[]
  upcoming: { title: string; event_date: string; event_time: string | null }[]
}

export async function getWeek(): Promise<Week> {
  return request<Week>(`${BASE}/entries/week`)
}

export async function getReport(days: number, topics: boolean): Promise<Blob> {
  const resp = await fetch(`${BASE}/entries/report.pdf?days=${days}&topics=${topics}`, { headers: authHeaders() })
  if (!resp.ok) throw new Error('The PDF couldn’t be made. Try again in a moment.')
  return resp.blob()
}

export interface SafetyPlan {
  signs: string[]
  steps: string[]
  people: { name: string; phone: string }[]
  reasons: string[]
}

export async function getSafetyPlan(): Promise<SafetyPlan | null> {
  return request<SafetyPlan | null>(`${BASE}/entries/safety-plan`)
}

export async function saveSafetyPlan(plan: SafetyPlan): Promise<SafetyPlan> {
  return request<SafetyPlan>(`${BASE}/entries/safety-plan`, { method: 'PUT', body: JSON.stringify(plan) })
}

// --- community reports ---

export type ReportReason = 'hurtful' | 'unsafe' | 'spam' | 'worried'

export interface ReportedMessage {
  id: string
  handle: string
  content: string
  channel: string | null
  hidden: boolean
  reasons: ReportReason[]
}

export async function reportMessage(id: string, reason: ReportReason): Promise<{ hidden_for_you: boolean }> {
  return request(`${BASE}/community/messages/${id}/report`, { method: 'POST', body: JSON.stringify({ reason }) })
}

export async function getReports(): Promise<ReportedMessage[]> {
  return request<ReportedMessage[]>(`${BASE}/community/reports`)
}

export async function reviewReport(id: string, keep: boolean): Promise<void> {
  await request(`${BASE}/community/reports/${id}`, { method: 'POST', body: JSON.stringify({ keep }) })
}
