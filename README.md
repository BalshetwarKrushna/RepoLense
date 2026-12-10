# RepoLense — Software Reverse Engineering & Architecture Recovery Platform

RepoLense analyzes public GitHub repositories (or built-in sample projects) statically without executing, importing, building, or installing untrusted repository code. It recovers architecture layers, REST APIs, database schemas, dependency graphs, static execution flows, full-stack feature traces, change impact simulations, quality/security findings, documentation vs. code checks, developer onboarding roadmaps, and exportable technical documentation.

## Prerequisites

- **Python**: 3.11 or 3.12 (tested on 3.11.9)
- **Node.js**: 18+ or 20+ (tested on v22.14.0) with npm
- **Git**: installed and available on `PATH` (for cloning public GitHub repositories)

## Project Structure

```text
Repol/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI REST endpoints
│   │   ├── core/           # URL validation, path confinement, secret masking
│   │   ├── models/         # SQLAlchemy SQLite tables
│   │   ├── parsers/        # Language & framework parsers + registry
│   │   ├── services/       # Analysis engine, graphs, flows, impact, search, AI assistant, docs export
│   │   ├── utils/          # AST & parsing helpers
│   │   ├── config.py       # Pydantic settings
│   │   ├── database.py     # SQLite + FTS5 initialization
│   │   └── main.py         # FastAPI app entrypoint
│   ├── tests/              # Pytest unit & integration tests
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── components/     # CodeViewer, MermaidDiagram, EvidenceBadge, shared UI states
│   │   ├── context/        # ThemeContext & ToastContext
│   │   ├── hooks/          # Data fetching hook
│   │   ├── layouts/        # Collapsible sidebar & app shell
│   │   ├── pages/          # 17 interactive analysis & management pages
│   │   └── services/       # Axios API client
│   ├── package.json
│   ├── vite.config.js
│   └── .env.example
├── sample_repositories/    # Built-in sample projects for verification
├── data/                   # SQLite database (auto-created)
└── workspace/              # Isolated cloned repo workspaces (auto-created)
```

## Installation & Setup

### 1. Backend Setup

**Windows (PowerShell / CMD):**
```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

*(Optional)* Copy `backend/.env.example` to `backend/.env` if you want to customize limits or provide a `GEMINI_API_KEY`. RepoLense works fully locally without an API key.

### 2. Frontend Setup

```bash
cd frontend
npm install
```

*(Optional)* Copy `frontend/.env.example` to `frontend/.env` if your backend runs on a non-default URL (the Vite dev server proxies `/api` to `http://127.0.0.1:8000` by default).

## Running Locally

Start the backend in terminal 1:
```powershell
cd backend
.venv\Scripts\activate   # or: source .venv/bin/activate on macOS/Linux
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Start the frontend in terminal 2:
```bash
cd frontend
npm run dev
```

Open in your browser:
- **Frontend**: http://localhost:5173
- **Backend API**: http://127.0.0.1:8000
- **Interactive API Docs**: http://127.0.0.1:8000/docs

Local SQLite storage (`data/repolense.db`) and clone workspaces (`workspace/`) are created automatically on startup.

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `GEMINI_API_KEY` | *(empty)* | Optional Google Gemini API key (only used when user opts in per chat) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model ID |
| `REPOLENSE_DATA_DIR` | `data` | Directory for SQLite database |
| `REPOLENSE_WORKSPACE_DIR` | `workspace` | Directory for cloned repositories |
| `REPOLENSE_SAMPLES_DIR` | `sample_repositories` | Directory containing built-in sample repos |
| `REPOLENSE_MAX_FILES` | `2000` | Max analyzed files per repository |
| `REPOLENSE_MAX_FILE_BYTES` | `1000000` | Max bytes per analyzed file |
| `REPOLENSE_MAX_TOTAL_BYTES` | `50000000` | Max total scanned source bytes |
| `REPOLENSE_MAX_CLONE_BYTES` | `200000000` | Max cloned repository size |
| `REPOLENSE_CLONE_TIMEOUT` | `120` | Git clone timeout (seconds) |
| `REPOLENSE_ANALYSIS_TIMEOUT` | `180` | Static analysis timeout (seconds) |

## Built-in Sample Repositories

You can test RepoLense immediately without internet access using the built-in samples on the Home page:
- `express_react`: React + Axios frontend with Express + Mongoose backend and circular utils.
- `fastapi_sqlalchemy`: FastAPI routers + SQLAlchemy models + SQL migrations + tests + README mismatches.
- `flask_app`: Flask endpoints with hardcoded credential masking and unsafe SQL detection.
- `spring_java`: Basic Java Spring Boot controller & JPA entities.
- `no_database`, `no_api`, `malformed`, `unsupported_lang`: Edge cases for empty states, syntax errors, and unsupported languages.

## Running Tests

**Backend (Pytest):**
```bash
cd backend
python -m pytest tests -v
```

**Frontend production build:**
```bash
cd frontend
npm run build
```

## Troubleshooting

- **Git clone fails**: Ensure `git` is installed on `PATH` and the target repository URL is a public `https://github.com/owner/repo` URL.
- **Port already in use**: Change the Vite port or stop existing processes using ports `8000` or `5173`.
- **AI Assistant shows Local Mode**: Set `GEMINI_API_KEY` in `backend/.env` and restart Uvicorn, then check the opt-in toggle in the AI Assistant page.
