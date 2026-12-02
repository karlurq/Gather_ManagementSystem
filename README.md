# Gather: Event Management System

A web app for running events: event creation, registration, scheduling, attendance with QR check-in, team roles, venues, budgets and reports.

This README covers **only what you need to install and run the project**.

- **Frontend:** React + Vite (port 5173)
- **Backend:** Python FastAPI (port 8000)
- **Database:** SQLite, created automatically (no database setup needed)

---

## 1. Requirements

Install these first, then reopen your terminal.

| Software | Version | Download |
| --- | --- | --- |
| Python | 3.12 or newer (developed on 3.14) | https://www.python.org/downloads/ |
| Node.js | 20 or 22 (LTS) | https://nodejs.org/ |
| Git *(only to clone from GitHub)* | any | https://git-scm.com/downloads |

On Windows, tick **"Add python.exe to PATH"** in the Python installer.

Check the installs:

```bash
python --version
node --version
npm --version
```

You also need an internet connection for the install steps below.

---

## 2. Get the project

```bash
git clone <https://github.com/karlurq/Gather_ManagementSystem>
cd <Gather_ManagementSystem>
```

Or download the ZIP from GitHub, extract it, and open a terminal in the extracted folder (the one containing `backend` and `frontend`).

---

## 3. Set up the backend

Open a terminal in the `backend` folder.

**Windows**

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

**macOS / Linux**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### The `.env` file

DATABASE_URL=sqlite:///./events.db
OPENAI_API_KEY=
OPENAI_BASE_URL=https://api.groq.com/openai/v1
OPENAI_MODEL=openai/gpt-oss-120b
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=karlaurquiza560@gmail.com
SMTP_PASSWORD=mmnneibrhdtjqyaf
SMTP_FROM=karlaurquiza560@gmail.com
APP_URL=http://localhost:5173


To test an AI key, run `python check_ai.py` inside `backend`. Restart the backend after changing `.env`.

> Never upload your real `.env` to GitHub. It is already listed in `.gitignore`.

---

## 4. Set up the frontend

Open a **second** terminal in the `frontend` folder:

```bash
cd frontend
npm install
```

---

## 5. Run the project

You need both terminals running at the same time.

**Terminal 1: backend** (from `backend`, with the virtual environment active)

```bash
uvicorn app.main:app --reload
```

**Terminal 2: frontend** (from `frontend`)

```bash
npm run dev
```

Then open **http://localhost:5173** in your browser.

If the backend terminal says `uvicorn` is not found, the virtual environment is not active. Run `.venv\Scripts\activate` (Windows) or `source .venv/bin/activate` (macOS/Linux) in that terminal first.

---

## 6. First use

The database is created automatically the first time the backend starts. It starts empty, so:

1. Click **Register** and create an **organizer** account (an organization name plus the event leader's name). The first organizer account is the owner of any existing data.
2. Create a venue and an event from the sidebar.
3. To test the attendee side, register a second account as an **attendee**. Use a private window or a second browser, because one browser keeps only one sign-in at a time.

---

## 7. Optional: single-server mode

To serve the finished frontend from the backend alone (only one terminal):

```bash
cd frontend
npm run build
cd ../backend
uvicorn app.main:app
```

Then open **http://127.0.0.1:8000**.

---

## 8. Optional: run the tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest tests -q
```

The tests use a temporary database and need no AI key.

---

## 9. Using the QR scanner and camera

The camera works on `http://localhost` on the same computer. Browsers block it on other addresses unless the page is served over **HTTPS**.

- Allow camera access when the browser asks (lock icon in the address bar, then Camera, then Allow).
- Close other apps that use the camera (Zoom, Teams, another tab).
- Without a camera, the scanner also accepts an uploaded QR image or a typed code.

To open the app on a phone on the same Wi-Fi, start the frontend with `npm run dev -- --host` and open the `Network:` address it prints. The camera on a phone needs an HTTPS link, for example from `ngrok http 5173`.

---

## 10. Troubleshooting

| Problem | Fix |
| --- | --- |
| `python` or `node` is not recognized | Install it, then close and reopen the terminal. On Windows, make sure "Add to PATH" was ticked. |
| `pip install` fails | Check your internet connection and that you are inside the `backend` folder with `.venv` active. |
| Page loads but shows errors or no data | The backend is not running. Start it (step 5) and refresh. |
| `Port 8000 is already in use` / `5173 is already in use` | Close the other program using it, or the old terminal that is still running the app. |
| "Assistant not set up" in the sidebar | Normal without an AI key. Add `OPENAI_API_KEY` to `backend/.env` and restart the backend if you want it. |
| Moved or renamed the project folder and the backend won't start | Delete `backend/.venv`, then repeat the steps in section 3 (skip the `.env` copy so your settings stay). |
| Copied the project from another computer and `npm run dev` or `pip` fails | Delete `backend/.venv` and `frontend/node_modules`, then repeat sections 3 and 4. |

---

## Project layout

```
backend/    FastAPI app (app/), tests, requirements.txt, .env.example
frontend/   React + Vite app (src/), package.json
```
