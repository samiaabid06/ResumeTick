 <p align="center"><img src="app/static/logo.svg" width="72" alt="ResumeTick logo"></p>
<h1 align="center">ResumeTick</h1>
<p align="center">Finds the weak lines in your resume and shows you how to fix each one.</p>

<p align="center">
  <a href="https://resumetick.onrender.com"><strong>🚀 Live Demo</strong></a>
</p>

![ResumeTick landing page](docs/landing.jpg)

ResumeTick reads a PDF or Word resume, explains its score, shows how to improve each weak line, answers questions, and suggests companies that match your skills. It is a Python web app that works on computers and phones.

## Features

- **Accounts:** sign up, log in, and delete your data at any time.
- **Dashboard:** your score, what to fix first, your skills and your past scores, on the first page after you log in.
- **A card for each weak line:** what is missing, questions that help you find the facts, a rewrite to finish, and a version for when you have no numbers.
- **Score out of 100:** five simple checks, each with the reason for its points. The score is ready at once and does not depend on the AI.
- **AI review:** runs in the background. It adds a summary, next steps and its own advice on up to 10 weak lines, all marked "AI".
- **Job post match:** paste a job post to see which of its skills you have and which are missing.
- **AI Coach:** ask anything about your resume, including follow-up questions, using an OpenRouter or NVIDIA key. Without a key, it answers common questions with built-in tips. Every answer says whether it came from the AI.
- **Company suggestions:** ranked by your skills, with a link to search for openings.
- **Word download:** the improved text, ready to paste into your own layout.

## Screenshots

| Review | Coach, without an AI key |
|---|---|
| ![Resume review with a score and cards](docs/review.jpg) | ![Coach chat](docs/coach.jpg) |

| Companies | Sign up |
|---|---|
| ![Company suggestions](docs/companies.jpg) | ![Sign up page](docs/signup.jpg) |

**On a phone**

![Dashboard, one card and companies on a phone](docs/phone.jpg)

The resume in these pictures is made up.

## Run it

You need [Python](https://www.python.org/downloads/) 3.10 or newer. On Windows, tick **Add python.exe to PATH** when you install it.

ResumeTick is one FastAPI app. It serves the pages, styles and scripts itself, so there is **no separate frontend to start**.

**Windows (PowerShell)**

Open PowerShell in this folder, the one with `run.py`, and run these lines one at a time.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python run.py
```

If PowerShell refuses to run `Activate.ps1`, run `Set-ExecutionPolicy -Scope Process RemoteSigned` and try that line again.

**Mac or Linux**

```
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
[ -f .env ] || cp .env.example .env
python run.py
```

Next time, only activate the environment and run `python run.py`. Press Ctrl+C in the terminal to stop.

**Open the address printed in the first lines**, for example `Open ResumeTick at http://127.0.0.1:8000`.

| Page | Address |
|---|---|
| App | http://127.0.0.1:8000 |
| API documentation | http://127.0.0.1:8000/docs |
| Health check | http://127.0.0.1:8000/healthz |

If another program already uses port 8000, ResumeTick takes the next free port and prints it. Use that number in the addresses above. To choose the port yourself, run `$env:PORT = "8080"` first (Mac or Linux: `PORT=8080 python run.py`).

If you see `{"detail":"Not Found"}` on the home page, that address belongs to a different app. Check the printed address.

## Fix a weak line

![One card: the original bullet, what is missing, what you can add, and two rewrites](docs/card.jpg)

1. **Read "What's missing".** It says what a recruiter cannot tell from your line.
2. **Answer the questions that fit your work** and skip the others. Not every line needs a number.
3. **Press "Edit the rewrite"** and replace each [placeholder] with a real fact. The page lists the ones that are left, and it saves the line when none are.
4. **No exact numbers?** Start from the version under "If you have no numbers". Say how often you did it, how big the task was, or who used your work.

Do not use a number you cannot explain in an interview.

- **Copy** puts the text on your clipboard.
- **Save to my improved copy** keeps your version next to the original line. The original is never changed, and **Undo** brings its card back.
- **Download improved text (Word)** gives you the whole resume with your saved lines.

## Turn on the AI

1. Open the `.env` file you made above.
2. Paste your key after `AI_API_KEY=`.
3. The file is set up for OpenRouter. For an NVIDIA key, change `AI_BASE_URL` to the address below and `AI_MODEL` to a model from NVIDIA's site.
4. Stop the app and start it again.

| Service | Get a key | `AI_BASE_URL` |
|---|---|---|
| OpenRouter | https://openrouter.ai/keys | `https://openrouter.ai/api/v1` |
| NVIDIA | https://build.nvidia.com | `https://integrate.api.nvidia.com/v1` |

To use another model, change `AI_MODEL` to its exact ID from the service's website. Free models have limits: a free OpenRouter account gets 50 requests a day, shared by **every app** that uses the account. One new resume uses one request, and so does each coach question. Uploading the same resume again for the same role uses none.

Keep `.env` private. Git already ignores it. When the AI is on, resume text is sent to the service you chose, without your email address and phone number. Free models may keep what they receive, so check your privacy settings at https://openrouter.ai/settings/privacy.

## The AI review

The score and the built-in cards are ready in about a second. The AI review then runs in the background, usually for 20 to 60 seconds. You can use every page while it works.

| You see | What it means |
|---|---|
| A card marked **AI** | The AI wrote it from your resume. If one part is marked **Built-in check**, the AI's version was missing or added a fact you never wrote. |
| A card marked **Built-in check** | It comes from fixed rules in ResumeTick, not from the AI. It has the same parts and you use it in the same way. |
| **The AI review did not finish** | The page gives the reason. Your score and the built-in cards are complete. |
| **The AI's answer was incomplete** | The answer stopped too early. The AI cards that did arrive are kept. |

**To run a failed review again,** press **Try the AI review again** on the review page or the dashboard. It uses one AI request.

| Reason on the page | What to do |
|---|---|
| Today's free AI requests are used up | Wait until midnight UTC (5:30 am in India), or add credit to your OpenRouter account. |
| The AI service is busy, had a problem, did not answer or took too long | Try again in a few minutes. |
| The AI ran out of room, or its answer could not be read | Try again. If it keeps happening, choose another `AI_MODEL`. |
| The AI key was not accepted, or the model was not found | Check `AI_API_KEY` and `AI_MODEL` in `.env`, then restart the app. |

AI models make mistakes. Read each suggestion, and use only what is true.

## How it works

```mermaid
flowchart LR
  A[PDF or Word file] --> B[reader<br>sections and lines]
  B --> C[analyzer and feedback<br>score and cards]
  B --> D[matcher<br>skills, role, companies]
  C --> F[Review page and dashboard]
  D --> F
  C -. in the background .-> E[AI review<br>optional]
  E -.-> F
  F --> G[coach]
```

- **Closest role:** the resume and each role description become TF-IDF vectors, compared with cosine similarity (scikit-learn).
- **Company match:** the share of a job's typical skills found on the resume.
- **Built-in cards:** `feedback.py` works out what kind of work a line describes, such as testing or social media, and what it lacks. Its questions and wording are in `data/feedback.json`.
- **AI safety check:** a suggested line is dropped if it adds a number, a tool, a name or a result that isn't in your original line. The built-in one is shown instead. In the coach's suggested wording, a number or result you never mentioned becomes a blank in [brackets].

**The background review, step by step**

1. An upload saves the lines, the score and the built-in cards, and shows them. Then `reviewer.py` starts the AI review.
2. `ai.py` sends one request with the resume, the score and up to 10 weak lines, and asks for JSON. Hidden thinking is switched off, because it uses the same tokens as the answer.
3. A dropped connection, a server fault or an empty answer gets one more try. A used-up limit or a wrong key does not.
4. The app checks `finish_reason` to see whether the answer was cut off. Then it reads the JSON, also inside a code fence or with words around it. Free models can make mistakes in JSON, such as a full stop where a comma belongs. In that case, or when the answer was cut off, `review_json.py` reads it field by field and keeps every complete part. A garbled part is left out, and the built-in one is shown instead.
5. The notes and the state of the review are saved in one database step, so a failure cannot damage the finished analysis.
6. The page asks `/review/status` until the state is `done` or `failed`.

The terminal shows one line for each AI answer, with its time, `finish_reason` and token counts. It never shows your key or the words of your resume.

## Project structure

```
resumetick/
├── run.py               starts the app
├── app/
│   ├── main.py          creates the app and connects the pages
│   ├── config.py        settings from .env
│   ├── db.py            SQLite and PostgreSQL tables and queries
│   ├── security.py      password hashing and login limits
│   ├── web.py           helpers shared by the pages
│   ├── routes/          accounts, dashboard, resume, coach, companies
│   ├── services/        reader, analyzer, feedback, matcher, coach, ai, review_json, reviewer
│   ├── data/            skills, roles, companies and advice (edit these)
│   ├── templates/       HTML pages
│   └── static/          styles, logo and small scripts
├── tests/               automatic tests
└── docs/                pictures for this page
```

**Built with** Python, FastAPI, Jinja2, SQLite, scikit-learn, pypdf, python-docx, HTML and CSS.

## Tests

Use the Python from `.venv`:

```
.venv\Scripts\python -m pytest       Windows
.venv/bin/python -m pytest           Mac or Linux
```

The tests use a temporary database and a pretend AI, so they never touch your data or your daily AI requests. To run them on PostgreSQL, set `TEST_DATABASE_URL` to an empty test database.

## Limits

- The company list is a starter list written by hand. Its skills are typical for each job title, not taken from live job posts.
- Scanned resumes (pictures of text) can't be read.
- The AI reviews up to 10 weak lines at a time. The others keep their built-in cards.
- The built-in advice is in English. It picks the kind of work from the words in a line, so an unusual job can get general questions.
- There is no password reset by email yet.
- The dashboard keeps the score of each upload, but only the latest resume can be opened.

## Deploy for free (Render + Neon)

The app supports SQLite locally and PostgreSQL in production. Render's free web service has an ephemeral filesystem, so do not deploy the local SQLite database there. Use Neon for persistent PostgreSQL storage.

1. Create a free PostgreSQL project at https://neon.com/. Copy its pooled or direct connection string and keep `sslmode=require` enabled.
2. Push this project to a GitHub repository. Do not commit `.env`, database files, or API keys.
3. In Render, choose **New → Blueprint**, connect the GitHub repository, and apply the included `render.yaml`.
4. When prompted, set `DATABASE_URL` to the Neon connection string and `AI_API_KEY` to the new OpenRouter key. The blueprint generates `SECRET_KEY` and enables secure cookies.
5. Wait for deployment, then open `/healthz` on the Render URL. It should return `{"status":"ok","database":"ok"}`.

Render's free web service can sleep after inactivity, so the first visit may take about a minute. Neon Free also scales its database compute to zero when idle. Free tiers are suitable for a demo or hobby project, not production uptime guarantees.

## Before you put it online

Use HTTPS, keep `COOKIE_SECURE=1` (it also turns `/docs` off), set `DATABASE_URL` to a persistent PostgreSQL database, and never put secrets in source control. ResumeTick stores account and resume data in its database; the local `storage/` directory is only used for SQLite development and a locally generated session secret.
