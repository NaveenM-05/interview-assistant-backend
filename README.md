# InterviewAI: Real-Time Interview Practice Assistant

A full-stack web app for practising **technical (DSA)** and **behavioral (STAR)** interviews by voice or text.
Candidates explain their approach out loud, talk through a solution with an AI interviewer, write code in a
built-in editor, and get feedback that tracks their weak areas over time.

The app includes the **Verified warm-up**, the grading method from our research paper
*"A Real-Time Multimodal Interview Practice Assistant for Technical and Behavioral Responses Using
Algorithmic Extraction and STAR Structuring"* (CSCT 2026, Springer, Paper ID 259).
There, the AI only *extracts* what the candidate said (each point backed by a quote from their answer), and
fixed rubric rules decide the grade.

---

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Setup and running](#setup-and-running)
- [Using the app](#using-the-app)
- [Configuration reference](#configuration-reference)
- [API reference](#api-reference)
- [Database](#database)
- [Testing](#testing)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)
- [Research paper](#research-paper)

---

## Features

| Feature | What it does |
|---|---|
| **Mock interview** | Pick DSA (19 topics, Easy/Medium/Hard) or Behavioral (Leadership, Conflict Resolution, …). Gemini generates a fresh question, then interviews you live: streaming replies, follow-up questions, and a code editor for DSA. A final "teacher" evaluation gives a score, feedback, and an optimal solution. |
| **Verified warm-up** | Before coding a DSA topic, explain a rubric problem out loud. The AI extracts your approach and time/space complexity, each backed by a quote from your answer. Deterministic rules then grade it (approach 4 + time 4 + space 2 = 10) and ask up to 2 follow-up questions. **Scoring 70% or more unlocks that topic's coding interview.** |
| **Voice in, voice out** | Speak your answers (browser speech recognition) and hear the interviewer (browser text-to-speech). You can also type. |
| **Feedback dashboard** | Accuracy per skill, weak areas (approach, time complexity, space complexity, or STAR parts), and prioritised practice recommendations. |

---

## How it works

```mermaid
flowchart LR
  subgraph Browser["Frontend (React + Vite)"]
    A[Setup page] -->|POST /generate_question| B[Interview room]
    B <-->|WebSocket /ws/interview/:id| C
    W[Warm-up page] -->|POST /api/verified/assess| V
    D[Dashboard] -->|GET /api/dashboard/:user| C
    A -.->|GET /api/verified/progress| V
  end
  subgraph Server["Backend (FastAPI)"]
    C[main.py<br/>interview + dashboard] --> L[llm_parser.py<br/>Gemini]
    C --> R[validator.py<br/>recommendation.py]
    V[verified_router.py] --> I[ia/ grading core<br/>extract → evidence check → rules]
  end
  C --> DB[(PostgreSQL)]
  V --> DB
  L --> G[Gemini API]
  I --> G
```

**Mock interview:**
1. The candidate chooses a topic on the Setup page.
2. The backend asks Gemini for a question plus its optimal approach and complexity, and stores them as a `DynamicSession`.
3. The interview room opens a WebSocket. Each spoken or typed answer (plus any code) is sent to the server, which streams back the interviewer's reply.
4. When the candidate finishes, the `evaluate_final` action streams a teacher evaluation. Graded turns and the final evaluation are saved as `PerformanceRecord`s, which feed the dashboard.

**Verified warm-up** (see [`VERIFIED_WARMUP.md`](VERIFIED_WARMUP.md)):
1. **Extraction:** Gemini returns structured fields (approach from a fixed list, Big-O, or STAR components), each with a verbatim quote.
2. **Evidence check:** any field whose quote is not found in the answer is dropped.
3. **Rules:** a deterministic rule engine compares the remaining fields with the rubric in `data/rubric/`. It returns a verdict (optimal / suboptimal / incorrect / incomplete / needs review), a score, and the next follow-up question.
4. **Storage:** finished warm-ups are saved in their own table (`verified_attempts`) and decide which topics are unlocked.

---

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 19, Vite 8, React Router 7, Tailwind CSS 4, Motion, Monaco Editor, lucide-react |
| Backend | Python, FastAPI, Uvicorn, WebSockets, SQLAlchemy 2, Pydantic 2 |
| Database | PostgreSQL (tested with [Neon](https://neon.tech) serverless Postgres; any PostgreSQL works) |
| AI | Google Gemini via `google-genai` (interviewer/teacher); Gemini 2.5 Flash via Google's OpenAI-compatible endpoint (warm-up extraction) |
| Voice | Browser Web Speech API (speech-to-text and text-to-speech); works best in Chrome or Edge |

---

## Project structure

```
interview_assistant_backend/
├── main.py                  # FastAPI app: /generate_question, dashboard, interview WebSocket
├── llm_parser.py            # All Gemini prompts: questions, interviewer turns, teacher evaluation
├── validator.py             # Checks LLM output against the rubric; normalises scores
├── recommendation.py        # Weakness scoring and practice recommendations
├── recommendation_service.py
├── models.py                # SQLAlchemy tables (see Database)
├── database.py              # DB engine/session from DATABASE_URL
├── init_db.py               # Creates tables + one sample DSA rubric (safe)
├── seed_db.py               # ⚠ Drops ALL tables, then re-creates and seeds them
├── seed_behavioral.py       # Adds a sample behavioral rubric
│
├── verified_router.py       # Warm-up API: /api/verified/*
├── verified_service.py      # Warm-up grading + unlock logic (pure Python, unit-tested)
├── verified_store.py        # Warm-up storage (table: verified_attempts)
├── ia/                      # Grading core from the research paper
│   ├── llm.py, prompts.py, schemas.py   # Schema-constrained extraction
│   ├── grounding.py                      # Evidence (quote) check
│   ├── bigo.py, paradigms.py             # Big-O parser, approach vocabulary
│   ├── rubric.py, rules.py               # Rubric loading, rule engine, STAR scoring
│   └── pipeline.py, state.py             # One turn end-to-end, follow-ups
├── data/rubric/             # dsa_problems.json (20 problems), behavioral_questions.json
├── VERIFIED_WARMUP.md       # Details of the warm-up feature
│
├── test_verified.py         # pytest: warm-up grading and unlock logic (offline)
├── test_recommendation.py   # Script: recommendation logic (offline)
├── test_validator.py        # Script: validator against the DB rubric (needs DB)
├── test_recommendation_db.py# Script: recommendations from DB records (needs DB)
├── test_ws.html             # Manual WebSocket tester
├── requirements.txt
│
└── frontend/
    ├── .env.example         # Frontend settings (API URL, WebSocket URL, user ID)
    ├── package.json
    └── src/
        ├── pages/           # Landing, Setup, InterviewRoom, VerifiedPractice, Dashboard
        ├── components/      # layout/, ui/, interview/, verified/
        ├── hooks/           # useInterviewSocket, useSpeechInput, useVoice, useTopicGate
        ├── lib/             # api.js, verifiedApi.js, topics.js, monacoTheme.js
        ├── context/         # Session state shared between pages
        └── config.js        # Reads VITE_* settings
```

---

## Prerequisites

| Requirement | Notes |
|---|---|
| **Python 3.10 or newer** | `python --version` |
| **Node.js 22 LTS** (or 20.19+) | `node --version`; needed for Vite 8 |
| **Git** | to clone the repository |
| **PostgreSQL database** | A free [Neon](https://neon.tech) project is the easiest option. A local PostgreSQL install also works. You need its connection string. |
| **Gemini API key** | Free from [Google AI Studio](https://aistudio.google.com/apikey) |
| **Chrome or Edge** | for voice input; other browsers can still type answers |

---

## Setup and running

You need **two terminals**: one for the backend and one for the frontend.

### 1. Clone the repository

```bash
git clone https://github.com/NaveenM-05/interview-assistant-backend.git
cd interview-assistant-backend
```

### 2. Backend: create a virtual environment and install packages

**Windows (PowerShell)**
```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
```

**macOS / Linux**
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Backend: create the `.env` file

Create a file named `.env` in the project root (next to `main.py`):

```env
DATABASE_URL=postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require
GEMINI_API_KEY=your_gemini_api_key_here
```

- **Neon:** copy the connection string from the Neon dashboard (*Connect → Connection string*). It already includes `sslmode=require`.
- **Local PostgreSQL:** for example `postgresql://postgres:yourpassword@localhost:5432/interview_ai`. Create the database first, and leave out `?sslmode=require`.
- `.env` is listed in `.gitignore`. **Never commit it or share your keys.**

### 4. Backend: set up the database

All tables are **created automatically** when the server starts, so this step only adds sample data.

```bash
python init_db.py           # adds a sample DSA rubric if the database is empty (safe)
python seed_behavioral.py   # adds a sample behavioral rubric (safe)
```

> ⚠ **`seed_db.py` deletes every table (including all interview history and progress) before re-seeding.**
> Use it only on a fresh or test database.

### 5. Backend: start the server

```bash
uvicorn main:app --reload
```

To check it's running:
- **http://127.0.0.1:8000/docs** shows the interactive API docs.
- **http://127.0.0.1:8000/api/verified/questions** returns the warm-up questions as JSON.

### 6. Frontend: install and start (second terminal)

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**.

The frontend talks to `http://127.0.0.1:8000` by default. If your backend runs somewhere else, copy
`frontend/.env.example` to `frontend/.env.local` and change the URLs. See [Configuration reference](#configuration-reference).

### Production build (optional)

```bash
cd frontend
npm run build      # output in frontend/dist/
npm run preview    # serve the built files locally
```

---

## Using the app

1. **Warm-up** (nav bar): choose *DSA explanation* or *Behavioral (STAR)*, pick a question, then press **Speak** or type your answer. Press **Check answer**.
   - You'll see the verdict, the score, your own words quoted under *Approach / Time / Space* (or under each STAR part), and a follow-up question that is read aloud.
   - Score **70% or more** on a DSA question to unlock that topic's coding interview.
2. **Mock interview**: choose the interview type, topic and difficulty.
   - Topics that have warm-up questions show a 🔒 until you pass their warm-up. Click **Start warm-up** to go there.
   - Topics without warm-up questions (Strings, Queues, Tries, Backtracking, 2D DP, Bit Manipulation, Math & Geometry) and all behavioral topics are always open.
3. **Interview room**: talk or type with the interviewer and write code in the editor. Finish to get the teacher evaluation and the optimal solution.
4. **Feedback dashboard**: review accuracy per skill, weak areas, and recommended practice.

Example warm-up answer for *Two Sum* that scores 10/10:
> "I'd use a hash map storing each number's index. For each number I check if target minus it is already in the map. That's O(n) time and O(n) space."

---

## Configuration reference

### Backend (`.env` in the project root)

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DATABASE_URL` | **yes** | none | PostgreSQL connection string |
| `GEMINI_API_KEY` | **yes** | none | Gemini key, used by the interviewer, the teacher and the warm-up |
| `VERIFIED_UNLOCK_THRESHOLD` | no | `0.7` | Warm-up score (0 to 1) needed to unlock a topic |
| `VERIFIED_LLM_MODEL` | no | `gemini-2.5-flash` | Model used for warm-up extraction |
| `VERIFIED_LLM_API_KEY` | no | `GEMINI_API_KEY` | Separate key for the warm-up, if you want one |
| `VERIFIED_LLM_BASE_URL` | no | Gemini OpenAI-compatible URL | Any OpenAI-compatible endpoint |
| `VERIFIED_LLM_TIMEOUT_S` | no | `45` | Timeout per warm-up LLM request (seconds) |
| `VERIFIED_LLM_MAX_TOKENS` | no | `4096` | Max output tokens for warm-up extraction |

The interviewer and teacher try `gemini-3.1-pro-preview` first and fall back to `gemini-2.5-flash`
(see `PRO_MODELS` / `FAST_MODELS` at the top of `llm_parser.py`).

### Frontend (`frontend/.env.local`, optional)

| Variable | Default | Purpose |
|---|---|---|
| `VITE_API_URL` | `http://127.0.0.1:8000` | Backend base URL |
| `VITE_WS_URL` | `VITE_API_URL` with `http`→`ws` | WebSocket base URL |
| `VITE_USER_ID` | `test_user_123` | User ID that progress and dashboard data are saved under |

Restart `npm run dev` after changing these.

---

## API reference

Interactive docs: **http://127.0.0.1:8000/docs**

| Method | Path | Description |
|---|---|---|
| `POST` | `/generate_question` | Body `{topic, difficulty, interview_type: "DSA" \| "BEHAVIORAL"}`. Generates a question, creates a session, returns its `session_id` |
| `WS` | `/ws/interview/{session_id}` | Live interview, described below |
| `GET` | `/api/dashboard/{user_id}` | Dashboard data: per-skill accuracy, weak areas, recommendations |
| `GET` | `/recommendations/{user_id}` | Same data as the dashboard |
| `GET` | `/api/verified/questions` | Warm-up questions (20 DSA problems + behavioral prompts), follow-up limit, unlock threshold |
| `GET` | `/api/verified/progress/{user_id}` | Per DSA topic: best warm-up score, number of attempts, unlocked or not |
| `POST` | `/api/verified/assess` | Body `{kind: "dsa" \| "star", question_id, transcript, followups_asked, user_id}`. Returns the verdict, extracted fields with quotes, next follow-up or feedback, and unlock status |

**WebSocket messages (client → server):** JSON with `transcript` (the candidate's words), optional `code`,
optional `user_id`, and `action: "evaluate_final"` to request the final evaluation.
**Server → client:** `{"type": "chunk", "text": "..."}` while streaming, then `{"type": "done", ...}` with the
structured result. Errors arrive as `{"error": "..."}`.

---

## Database

The tables are created automatically on startup (`Base.metadata.create_all`).

| Table | Contents |
|---|---|
| `problems_rubric` | Static rubric questions (category, skill, optimal approach and complexity) |
| `dynamic_sessions` | One row per generated interview: question, optimal answer, topic, difficulty |
| `message_history` | Conversation messages for each session |
| `performance_records` | One row per graded interview turn or final evaluation (skill, approach/time/space correct, score 0 to 1), used by the dashboard |
| `candidate_sessions` | Legacy table, not used by the current code |
| `verified_attempts` | Finished warm-up attempts (topic, score, verdict), used for unlocking |

---

## Testing

Run these from the project root with the virtual environment active.

| Command | Needs DB? | What it checks |
|---|---|---|
| `pip install pytest` then `python -m pytest test_verified.py -q` | no | Warm-up grading, evidence check, follow-ups, unlock threshold. Expect **9 passed** |
| `python test_recommendation.py` | no | Recommendation and priority logic (prints a report) |
| `python test_validator.py` | yes | Validator against the first rubric in the DB. Run `python init_db.py` first |
| `python test_recommendation_db.py` | yes | Recommendations from stored performance records |
| `cd frontend && npm run lint` | no | ESLint checks |
| `cd frontend && npm run build` | no | Production build of the frontend |

**Manual end-to-end check:**
1. Start both servers.
2. On *Mock interview*, pick **Arrays & Hashing**. It should be locked.
3. Do the **Two Sum** warm-up with the example answer above. You should see *Optimal, 10/10* and "Coding unlocked".
4. Click **Start coding interview** and generate a question.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `GEMINI_API_KEY is not set on the server` | Add the key to `.env`, then start `uvicorn` **from the project root** so `.env` is found |
| `ModuleNotFoundError: No module named 'ia'` (or `fastapi`, …) | Activate the venv and run commands from the project root. Run `pip install -r requirements.txt` again |
| Frontend shows *"Couldn't reach the server"* | The backend isn't running, or `VITE_API_URL` points to the wrong address |
| Database connection errors / SSL errors | Check `DATABASE_URL`. Neon needs `?sslmode=require`. A Neon database that's been idle may need a few seconds to wake up, so retry |
| Microphone does nothing | Use Chrome or Edge, allow microphone access, open the site on `localhost` (browsers only allow the mic on localhost or HTTPS), or type instead |
| Interviewer/teacher replies fail but the warm-up works | `gemini-3.1-pro-preview` may not be available for your key. Put `gemini-2.5-flash` first in `PRO_MODELS` in `llm_parser.py` |
| Gemini `429` / quota errors | You've hit the free-tier rate limit. Wait a minute or use a key with higher limits |
| Warm-up progress disappeared | `seed_db.py` was run (it drops all tables), or `VITE_USER_ID` changed |
| Windows: *"Deletion of directory … failed"* during `git checkout` | Stop `uvicorn` and `npm run dev` (Ctrl+C) before switching branches, then answer `n` and run `git pull` |

---

## Known limitations

- **Single user:** there is no login yet. Everything is saved under one user ID (`VITE_USER_ID`, default `test_user_123`).
- **Open CORS:** the backend allows all origins (`allow_origins=["*"]`). Restrict this before deploying publicly.
- **Small rubric:** the warm-up rubric covers 20 DSA problems, was written by the team, and has not been independently reviewed by faculty. Approaches it doesn't list are marked *Needs human review* rather than wrong.
- **English-only grading:** mixed-language answers are understood less reliably.
- **Speech recognition varies:** quality depends on the browser and microphone.
- **Lint warnings:** `npm run lint` reports issues in `components/interview/CodePanel.jsx` (the editor reads refs during render), `MessageBubble.jsx` and `lib/verifiedApi.js`. None of these stop the app from running.

---

## Research paper

The Verified warm-up implements the method from:

> M. T. S. Devi, Naveen M, Abhishek C, M Gokul, Abhishek R, Salna Joy.
> *A Real-Time Multimodal Interview Practice Assistant for Technical and Behavioral Responses Using Algorithmic
> Extraction and STAR Structuring.* 5th Congress on Smart Computing Technologies (CSCT 2026), Springer.
> Paper ID 259 (accepted, to appear).

Key results from the pilot study (41 spoken answers from 6 students):
- Word error rate: 18.6%
- Extraction F1: 0.96 for the approach and 0.87 for time complexity
- The system's verdict matched the rules applied to human labels for **83.3%** of DSA answers, versus 20.8% for a keyword baseline
- Median turn latency: 4,710 ms

**Team:** Department of Computer Science and Engineering, New Horizon College of Engineering, Bengaluru, India.
