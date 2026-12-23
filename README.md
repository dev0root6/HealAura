# HealAura

<p align="center">
  <img src="logo.png" alt="HealAura logo" width="200">
</p>

<p align="center">
  <strong>AI-assisted daily reflection for student well-being</strong>
</p>

<p align="center">
  <a href="#features">Features</a> •
  <a href="#architecture">Architecture</a> •
  <a href="#getting-started">Getting Started</a> •
  <a href="#api">API</a> •
  <a href="#project-layout">Project Layout</a> •
  <a href="#research">Research</a>
</p>

---

HealAura is a web app that helps students manage stress through structured daily reflection. Write or speak a short entry — HealAura segments it into clauses, classifies each as a **memory**, **event**, or **task**, tags sentiment, and extracts dates, times, and people. Events become email reminders. Voice entries get spoken replies.

> **Note:** HealAura is a reflection aid, not a medical treatment.

## Features

### Talk with AI
The daily reflection journal. Choose **Short** replies (a few listening words) or **Conversation** mode (HealAura reflects on today's turns and asks a follow-up). **Live talk** is hands-free: speak naturally, and a 2-second pause sends; the reply is spoken back and HealAura listens again.

Live talk can also do things when asked, in any supported language: save a reminder ("I have an interview tomorrow at 10", saved straight away here and, if connected, in Google Calendar, then read back; "make it 11" changes it and "cancel that" or **Undo** removes it), say what's coming up, and sum up the week's mood. Every turn is checked for crisis language first.

### Community
Discord-style channels (`#general`, `#exam-stress`, `#placements`, `#late-night`, `#small-wins`, `#vent`, plus user-created ones), all real-time over WebSocket: instant messages, typing indicators, presence counts, unread and @mention badges. Everyone picks a unique **community alias**. `@HealAura` asks the AI. **AI companions** (labelled as AI) offer supportive replies. Images can be shared (re-encoded, EXIF stripped). **Messages and images disappear after 24 hours.**

Any message can be **reported**. It disappears for the reporter at once, and for everyone after three different people report it. "I'm worried about this person" never hides anything; it shows how to help. Moderators (accounts with `is_admin` set in the `users` table) can keep or remove reported messages.

### Crisis Detection
Immediate safety net for self-harm language — in English, Tanglish, and Hinglish, including disguised spellings (`SU1c1de`, `s.u.i.c.i.d.e`, slang like "unalive"). Triggers a **crisis card** with helplines (Tele-MANAS 14416, toll-free 1-800-891-4416, emergency 112), and alerts close friends by email.

### Close Friends & Well-being Agent
Add people you trust. When a background agent detects sustained distress, it emails you a check-in with helplines and **asks you first** whether to tell those friends. No answer means nobody is told, and the question lapses after 24 hours. A crisis is the exception: they are emailed straight away. It never shares what you wrote.

### My Trends
Daily sentiment breakdown (stacked bars) and a smoothed "heaviness" line (EWMA, ~1 week memory). Range picker for 14/30/90 days, stat tiles, and an accessible table view.

- **What came up on heavy days**: each moment gets a topic (studies, placements, family, sleep and so on), and the page counts how often each topic came up on heavy days and on other days. It appears after 3 heavy days, and never claims a cause.
- **Before and after**: once an event is over, HealAura asks "How did it go?" and sets the answer next to how you felt beforehand.
- **Share the trend, not the text**: a one-page PDF of the counts for a counsellor. It has no journal text, event names or friends' names, topics are optional, and HealAura sends it to nobody.

### Daily Life Diary
HealAura writes the day as a first-person diary page — title, mood, highlights, coming up — in the language you wrote in. Updates as the day goes on; browse earlier days. **My week** adds a short look back: what kept coming up, wins quoted in your own words, and the next 7 days.

### Calm
Guided breathing and the 5-4-3-2-1 grounding exercise, offered after a heavy entry, and a **personal safety plan** (warning signs, what helps, people to call, what matters). The app, the plan and the helplines open without internet: a service worker keeps the app's own files, and a copy of the plan stays on the device until sign-out.

### Email Reminders
Events you mention ("interview tomorrow at 10") are emailed 1 hour before, or at 8 AM on the day if there's no time.

### Google (optional)
- **Sign in with Google**: uses only the name and email address.
- **Calendar**: reminders can be copied to a separate "HealAura" calendar, with a short neutral name instead of journal text. Edits and deletions made in HealAura follow. Check-in, short break and wind-down slots can be added too.
- **Know my week**: a separate permission that lets HealAura read the next 7 days of the main calendar. Event names are sent to the AI that writes the replies.
- **Drive**: saves the whole diary as one Google Doc, on request or automatically every day, week or month. HealAura can only see files it made.

### My places
Ask in Live talk ("I went to Marina Beach and loved it, save it as a best place"). HealAura finds it on the map, reads back the name and city, and saves it after a yes, with your words and mood. **My places** opens the chosen place on Google Maps; **All pins** shows them together on OpenStreetMap. A place OpenStreetMap doesn't know can still be saved and opened in Google Maps. Only the place name and city are sent to the map search (Nominatim, with Photon as backup). Google has no way for apps to add to someone's saved places in Google Maps, so each place links there instead.

### Accounts & Profiles
Self-registration with email verification (6-digit code). Profile: preferred name, language (12 options including Tanglish/Hinglish), interests, and a verified email.

### Confidence & Active Learning
Each classification gets a confidence score via self-consistency (multiple concurrent LLM calls). Low-confidence segments are surfaced with "I'm not sure I read this one right — is it?" for user confirmation.

When you correct a reading, your most similar past corrections go into the prompt as examples, for your account only. An entry read the way you taught it is marked **Learned from you**.

### Voice
If Sarvam fails or is too slow, ElevenLabs takes over speech-to-text and text-to-speech (when `ELEVENLABS_API_KEY` is set). 7 Indian voices (Sarvam Bulbul) and 6 international voices (Groq Orpheus, English). Replies follow the language the person writes in.

## Architecture

- **Backend** — [FastAPI](https://fastapi.tiangolo.com/) (Python), served with Uvicorn. Persists to Neon (hosted Postgres) via `asyncpg`. Uses [Sarvam AI](https://www.sarvam.ai/) for classification, sentiment, NER (Sarvam-105B), speech-to-text (Saaras v3, handles code-mixed Tanglish/Hinglish), and text-to-speech (Bulbul v3). Background tasks (reminders, message expiry) run in-process via the scheduler.
- **Frontend** — React 19 + TypeScript, built with [Vite](https://vitejs.dev/). Talks to the backend through Vite's dev proxy.

## Getting Started

### Prerequisites

- Python 3.11+
- Node.js 18+ and npm
- A [Neon](https://neon.tech/) Postgres database (or any Postgres via `postgresql://`)
- A [Sarvam AI](https://www.sarvam.ai/) API key (see below)

### Getting a Sarvam AI API Key

HealAura uses [Sarvam AI](https://www.sarvam.ai/) for all NLP — text classification, sentiment analysis, named-entity recognition (Sarvam-105B), speech-to-text (Saaras v3), and text-to-speech (Bulbul v3). It handles code-mixed input (Tanglish, Hinglish) natively.

1. **Sign up** at [indus.sarvam.ai](https://indus.sarvam.ai/)
2. **Create an API key** at [Key Management](https://indus.sarvam.ai/key-management)
3. **Copy the key** into your `.env` file as `SARVAM_API_KEY`

**Pricing:** Pay-as-you-go with ₹100 in free credits on sign-up (no expiry). Example rates:

| Service | Model | Rate |
| --- | --- | --- |
| Text (chat/classify) | Sarvam-105B | ₹15 input / ₹60 output per 1M tokens |
| Speech-to-text | Saaras v3 | ₹0.49 per minute |
| Text-to-speech | Bulbul v3/v4 | ₹1.00 per 1,000 characters |

Prices in INR, exclude GST. Monitor usage and rate limits at [indus.sarvam.ai/billing](https://indus.sarvam.ai/billing).

**API details:**
- Base URL: `https://api.sarvam.ai`
- Auth header: `api-subscription-key: <YOUR_SARVAM_API_KEY>`
- Python SDK (optional): `pip install -U sarvamai`
- HealAura calls Sarvam directly via HTTP in `backend/sarvam_client.py` — no SDK needed.

**Rate limits:** Each entry makes 3–4 concurrent Sarvam calls (1 classification + 2 confidence samples + 1 back-channel). Free-tier rate limits may cause HTTP 429 on heavy use. Check limits at [indus.sarvam.ai/rate-limits](https://indus.sarvam.ai/rate-limits).

### Configuration

```bash
cp .env.example .env
```

| Variable | Required | Description |
| --- | --- | --- |
| `SARVAM_API_KEY` | yes | Sarvam AI API key |
| `NEON_DATABASE_URL` | yes | Postgres connection string (`?sslmode=require` for Neon) |
| `SARVAM_STT_MODEL` | no | Speech-to-text model (default `saaras:v3`) |
| `SARVAM_STT_MODE` | no | STT mode (default `codemix`) |
| `SARVAM_TTS_MODEL` | no | Text-to-speech model (default `bulbul:v3`) |
| `SARVAM_TTS_SPEAKER` | no | Fallback TTS voice (default `ishita`) |
| `SARVAM_TTS_LANGUAGE` | no | TTS language (default `en-IN`) |
| `SMTP_USER` | for email | Gmail address for sign-up codes and check-ins |
| `SMTP_PASSWORD` | for email | Gmail app password (needs 2FA) |
| `SMTP_HOST` / `SMTP_PORT` | no | Defaults `smtp.gmail.com` / `587` |
| `SMTP_FROM_NAME` | no | Sender display name (default `HealAura`) |
| `GROQ_API_KEY` | for companions | Groq key for community companions and Orpheus voice |
| `ELEVENLABS_API_KEY` | no | Backup for speech when Sarvam fails |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | for Google | OAuth client, see [Google setup](#google-setup) |
| `APP_URL` | no | Address people open, used for Google's return link (default `http://localhost:5173`, or the production domain on Vercel) |
| `PLACE_HOME_COUNTRY` | no | Country searched first when no city is given (default `in`) |
| `PLACE_SEARCH_USER_AGENT` | no | Name this app gives the map search |
| `GROQ_CHAT_MODEL` | no | Companion model (default `openai/gpt-oss-20b`) |
| `COMMUNITY_COMPANIONS` | no | `0` disables companions (default on) |
| `CONFIDENCE_SAMPLES` | no | Extra classification samples per entry (default `2`; `0` disables) |
| `REMINDER_TIMEZONE` | no | Timezone for reminders (default `Asia/Kolkata`) |
| `NEON_FORCE_IPV4` | no | Force IPv4 for Neon connections on networks with broken IPv6 |

Without `SMTP_USER` / `SMTP_PASSWORD` the app runs fine — email features are skipped, and sign-up codes print to the backend log.

### Google setup

1. In [Google Cloud Console](https://console.cloud.google.com/), choose a project and enable the **Google Calendar API** and **Google Drive API**.
2. On the OAuth consent screen, choose External and add the people who will use it as **test users** (up to 100). In testing mode Google ends Calendar and Drive access after 7 days, and HealAura asks the person to connect again.
3. Create an OAuth client of type **Web application** with these authorised redirect URIs:
   - `http://localhost:5173/auth/google/callback`
   - `https://<your-domain>/auth/google/callback`
4. Put its ID and secret in `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Changing the secret later disconnects everyone's Calendar and Drive, because stored tokens are encrypted with it.

### Backend (port 8000)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd backend
uvicorn main:app --reload --port 8000
```

The database schema is created on first startup. Check `http://127.0.0.1:8000/health` to confirm.

### Frontend (port 5173)

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. The Vite dev server proxies API requests to the backend. Run the API as a single worker (the live community room is in-process).

## Deploy on Vercel

Frontend and API deploy together as one project (`vercel.json`, using Vercel Services).

1. `npx vercel login`, then `npx vercel link` in the repo root.
2. Add these environment variables for Production: `NEON_DATABASE_URL`, `SARVAM_API_KEY`, `GROQ_API_KEY`,
   `SMTP_USER`, `SMTP_PASSWORD`, and `CRON_SECRET` (a random string of 16+ characters). Don't set `NEON_FORCE_IPV4`.
   Optional: `ELEVENLABS_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`.
3. `npx vercel deploy --prod`

What differs from running locally:

- Event reminders, automatic diary backups and the 24-hour community clean-up run from a schedule (`/jobs/run`) every 15 minutes instead of
  in-process loops, so a "1 hour before" email can arrive about 30 to 60 minutes before the event.
- The API runs as several instances. Live community events travel between them through Postgres `LISTEN/NOTIFY`,
  which uses Neon's direct (non-pooled) host.
- Vercel limits uploads to 4.5 MB, so photos are shrunk in the browser and recordings use a speech bitrate.
- API dependencies for Vercel are in `backend/pyproject.toml`; keep them in step with `requirements.txt`.

## Android app

Download the APK from [Releases](https://github.com/dev0root6/HealAura/releases/latest) and open it on an Android 7 or newer phone. Android asks you to allow installs from your browser the first time.

The app (`android/`) is a Trusted Web Activity: it opens the live site full screen, so it gets new features whenever the site is deployed, without a new APK. Phones get their own layout (`frontend/src/phone.css`). The address bar is hidden because `frontend/public/.well-known/assetlinks.json` names the app and its signing key.

To build it, you need JDK 17 or newer and the Android SDK (`ANDROID_HOME`):

```bash
cd android && ./gradlew assembleRelease
```

The signing key is not in this repository. Gradle looks for `healaura.jks` (alias `healaura`) and `password.txt` in `~/HealAura-signing`, or the folder in `HEALAURA_SIGNING_DIR`; without them the APK is unsigned. If you use your own key, change the site address in the app and the fingerprint in `assetlinks.json` too.

## API

Interactive docs at `http://127.0.0.1:8000/docs` while the backend runs. All endpoints except `/health`, `/auth/login`, and `/auth/register/*` require `Authorization: Bearer <token>`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Health check |
| `POST` | `/auth/login` | Log in → bearer token |
| `POST` | `/auth/logout` | Invalidate token |
| `GET` | `/auth/me` | Current user |
| `POST` | `/auth/register/start` | Email verification code |
| `POST` | `/auth/register/verify` | Check code → sign-up token |
| `POST` | `/auth/register/complete` | Create account → bearer token |
| `GET` / `PUT` | `/auth/profile` | View / update profile |
| `GET` | `/auth/languages` | Available languages |
| `POST` | `/entries` | Submit text entry (`mode`: `short` or `long`) |
| `GET` | `/entries?date=` | List entries (optional date filter) |
| `PATCH` | `/entries/{id}` | Correct a classification |
| `GET` | `/entries/messages` | Conversation thread |
| `GET` | `/entries/day?date=` | Daily diary page |
| `GET` | `/entries/trends?days=` | Sentiment trends |
| `POST` | `/entries/audio` | Submit voice entry |
| `POST` | `/entries/speech` | Synthesize spoken reply |
| `GET` | `/entries/voices` | Available voices |
| `POST` | `/entries/live` | One Live talk turn, may act on a request |
| `POST` | `/entries/live/answer` | Save or cancel the waiting reminder |
| `GET` | `/entries/places` | Saved places |
| `DELETE` | `/entries/places/{id}` | Remove a place |
| `GET` | `/events` | List reminders |
| `PUT` / `DELETE` | `/events/{id}` | Edit / remove a reminder (and its calendar copy) |
| `POST` | `/auth/google/start` | Link to Google for sign-in or one permission |
| `GET` / `DELETE` | `/auth/google/connection` | View / disconnect Google |
| `PUT` | `/auth/google/routines` | Repeating self-care slot in the calendar |
| `POST` | `/auth/google/diary` | Save the diary to Drive now |
| `PUT` | `/auth/google/backup` | Automatic backup: `daily`, `weekly`, `monthly` or off |
| `GET` / `POST` | `/friends` | List / add close friends |
| `DELETE` | `/friends/{id}` | Remove a friend |
| `GET` | `/friends/alerts` | Check-in history |
| `POST` | `/friends/test-alert` | Send test email to friends |
| `GET` | `/counsellors` | Counsellor directory (demo) |
| `GET` / `POST` | `/community/channels` | List / create channels |
| `GET` / `POST` | `/community/channels/{id}/messages` | Channel messages |
| `GET` / `PUT` | `/community/alias` | Community alias |
| `GET` | `/community/members?q=` | @mention autocomplete |
| `POST` | `/community/images` | Upload image (≤ 8 MB) |
| `WS` | `/community/ws` | Real-time feed |

## Project Layout

```
backend/
  main.py              App entrypoint, lifespan, /health
  routes/              auth, entries, events, friends, community, support
  auth.py              Password hashing, bearer-token sessions
  agent.py             Well-being agent: detects distress, alerts friends
  safety.py            Crisis phrase detection (multi-language, anti-evasion)
  classify.py          Sarvam classification, sentiment, NER, confidence scoring
  sarvam_client.py     Sarvam API client (chat, STT, TTS)
  groq_client.py       Groq API client (companions, Orpheus voice)
  backchannel.py       Short/conversation response generation
  companions.py        AI community companions
  daily.py             Daily diary generation
  trends.py            Sentiment trends and heaviness scoring
  voice.py             Voice routing (Sarvam/Orpheus), voice picker
  db.py                asyncpg pool, schema, queries
  models.py            Pydantic request/response models
  email_client.py      SMTP sender
  emails.py            Email templates (sign-up, check-in, reminders)
  scheduler.py         In-process reminder and expiry checks
  send_setup_reminders.py  One-time setup reminder for older accounts
frontend/
  src/App.tsx          Main app component
  src/api.ts           API client
  src/main.tsx         Entry point
  src/index.css        Styles
research_paper/
  HealAura_IEEE_Paper.md   IEEE-format research paper
  eval/                    Benchmark evaluation scripts and results
  figures/                 Paper figures
```

## Research

The `research_paper/` directory contains an IEEE-format paper on HealAura's approach: LLM-based clause-level classification with self-consistency confidence scoring, a human-in-the-loop active learning cycle, and a well-being agent with tiered alert gates. Evaluation scripts benchmark against TF-IDF + Logistic Regression baselines on code-mixed (Tanglish) data.

## Status

Early hackathon/demo build focused on the core reflection loop. Storage is standard backend Postgres and is **not yet privacy-hardened** — do not use real sensitive data.

## License

This project is currently unlicensed. All rights reserved.
