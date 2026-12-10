# RepoLense — AI-Powered Software Reverse Engineering and Architecture Recovery Platform

> **Technical & Research Documentation**: This `README.md` documents the complete system architecture, technology stack, static analysis algorithms, data models, security controls, UI/UX design system, API surface, evaluation benchmark repositories, and verified test results of **RepoLense** for academic and research paper preparation.

---

## 1. Abstract & Project Overview

**RepoLense** is a local-first, modular monolithic web platform for automated **software reverse engineering and architecture recovery**. Given a public GitHub repository URL (`https://github.com/owner/repo`) or a local sample codebase, RepoLense clones and scans the repository **strictly statically**—never executing, importing, building, or installing untrusted repository dependencies—and reconstructs:

1. **System Architecture Layers & Patterns** (Client-Server, Layered, MVC, Modular Monolith, Library).
2. **REST API Endpoints & Draft OpenAPI 3.0.3 Specifications** (including Express router mounting and FastAPI/Flask router prefixes).
3. **Database Schemas & ER Relationships** (distinguishing explicit foreign keys/relations from name-matched inferred links).
4. **File- and Module-Level Dependency Graphs** (cycles, degree centrality, external manifest reconciliation).
5. **Static Execution Flow Approximations** (Mermaid sequence diagrams with source line ranges).
6. **Full-Stack Feature Tracing** (linking Frontend HTTP calls → Backend Routes → Middleware → Handlers → Services → ORM/Models → Database).
7. **Change Impact Simulation** (reverse-dependency BFS traversal with explainable low/medium/high impact classification).
8. **Evidence-Based Findings (`verified` / `inferred` / `unknown`)**, **Documentation-vs-Code Consistency Checks**, **Missing Connection Detection**, **Code Quality & Security Static Checks**, **Local Setup Intelligence**, **Developer Onboarding Roadmaps**, **Snapshot Evolution Diffing**, and **Retrieval-Augmented Q&A** (local SQLite FTS5 mode + optional opt-in Google Gemini API).

---

## 2. Complete Technology Stack

### 2.1 Backend Stack (Python 3.11.9)

Pinned in [backend/requirements.txt](file:///c:/Users/Krushna/OneDrive/Desktop/Repol/backend/requirements.txt):

| Component | Package / Module | Version | Role in RepoLense |
| --- | --- | --- | --- |
| Web Framework | `fastapi` | `0.115.6` | REST API routing, OpenAPI docs (`/docs`), dependency injection, exception handling |
| ASGI Server | `uvicorn` | `0.32.1` | Local HTTP server bound to `127.0.0.1:8000` |
| Data Validation | `pydantic` | `2.10.4` | Request/response schema validation |
| Configuration | `pydantic-settings` | `2.6.1` | Environment-driven limits and path resolution (`Settings`) |
| ORM & Storage | `SQLAlchemy` | `2.0.36` | SQLite ORM models, WAL mode, foreign-key enforcement, FTS5 SQL queries |
| Database Engine | `sqlite3` (Python stdlib) + `FTS5` | Built-in | Persistent repository snapshots, jobs, chat history, onboarding state, full-text code index |
| Git Integration | `GitPython` | `3.1.43` | Reading cloned repository HEAD commit SHA and active branch metadata |
| Subprocess Cloning | `subprocess` + `git` CLI | Stdlib | Hardened shallow `--depth 1` clone with `shell=False` and disabled hooks/protocols |
| Python Parser | `ast` (Python stdlib) | Built-in | Exact AST parsing for Python modules, decorators, classes, calls, and McCabe complexity |
| JS/TS Parser | `tree-sitter` + `tree-sitter-javascript` + `tree-sitter-python` | `0.24.0` / `0.23.1` / `0.23.6` | Concrete syntax tree symbol extraction combined with structural regex scanning |
| Graph Analysis | `networkx` | `3.4.2` | Directed import graph (`DiGraph`), `simple_cycles`, and `degree_centrality` |
| HTTP Client | `httpx` | `0.28.1` | Optional outbound REST call to Google Gemini `generateContent` API |
| YAML / TOML / JSON | `PyYAML`, `tomllib`, `json` | `6.0.2` / Stdlib | Parsing `docker-compose.yml`, `pyproject.toml`, `package.json`, YAML/JSON configs |
| Concurrency | `concurrent.futures.ThreadPoolExecutor` | Stdlib | Bounded 2-worker background job queue with `threading.Event` cancellation & timeouts |
| Testing | `pytest` | `8.3.4` | Unit and FastAPI `TestClient` integration testing |

### 2.2 Frontend Stack (React + Vite + Tailwind CSS)

Pinned in [frontend/package.json](file:///c:/Users/Krushna/OneDrive/Desktop/Repol/frontend/package.json):

| Component | Package | Version | Role in RepoLense |
| --- | --- | --- | --- |
| UI Library | `react`, `react-dom` | `^18.3.1` | Component-driven SPA architecture (JavaScript / JSX) |
| Build Tool | `vite`, `@vitejs/plugin-react` | `7.3.8` / `^4.3.4` | Fast HMR dev server (`127.0.0.1:5173`), `/api` proxy to `8000`, production bundling |
| Styling | `tailwindcss`, `postcss`, `autoprefixer` | `^3.4.16` / `^10.4.20` / `^8.4.49` | Utility-first styling, light/dark theme class toggling, editorial tokens |
| Routing | `react-router-dom` | `^6.28.0` | Client-side routing across all 17 pages |
| HTTP Client | `axios` | `^1.7.9` | Typed API wrapper (`repolenseApi`) and proxy error diagnostics |
| Interactive Graphs | `@xyflow/react` | `^12.3.5` | Interactive zoomable/pannable node-edge diagrams (Architecture, ER, Dependencies, Feature Tracer) |
| Sequence & Flow Diagrams | `mermaid` | `^11.4.1` | Strict-mode (`securityLevel: 'strict'`) rendering of sequence and architecture flowcharts |
| Charts | `recharts` | `^2.15.0` | Responsive language distribution bar charts |
| Icons | `lucide-react` | `^0.468.0` | Crisp UI iconography across navigation, badges, and drawers |
| Code Viewer | Custom `CodeViewer.jsx` | Built-in | XSS-safe React token highlighter (no `dangerouslySetInnerHTML`), line numbers, line-jump scroll |
| E2E Testing | `@playwright/test` | DevDependency | Headless Chrome functional testing across all 17 views |

### 2.3 Design System

The interface follows a light-first editorial developer aesthetic inspired by the **Rekhchand Sahu Design System**:
- **Surfaces**: White (`#FFFFFF`) canvas, Snow (`#FDFDFD`) raised containers, Near Black (`#030303`) typography, with a toggleable Dark mode (`#0A0A0A` / `#111111`).
- **Accents**: Dark Red (`#90211D`) for brand identity, primary actions, and active indicators; Dark Blue (`#346279`, `#2B5164`) for evidence links, charts, and verified badges.
- **Typography**: `Editorial New` / `Cormorant Garamond` serif display headings (`-0.03em` tracking), `Neue Montreal` / `Plus Jakarta Sans` UI body, and `Supply Mono` / `JetBrains Mono` for code, paths, and metrics.
- **Depth & Geometry**: `4px` corner radii (`rounded-[4px]`), `1px` hairline borders (`rgba(0,0,0,0.07)`), and inset surface rings (`inset 0 0 0 1px rgba(0,0,0,0.04)`) without drop shadows.

---

## 3. System Architecture & Reverse Engineering Pipeline

```mermaid
flowchart LR
    UI["React + Vite Frontend (17 Pages)"] -->|HTTP JSON /api/*| API["FastAPI Router (routes.py)"]
    API -->|Submit Job| Jobs["Bounded ThreadPoolExecutor (jobs.py)"]
    Jobs -->|Hardened Clone| Git["git clone --depth 1 (engine.py)"]
    Jobs -->|Walk & Filter| Scan["File Scanner & Limits (scanner.py)"]
    Scan -->|Dispatch by Language| Reg["Parser Registry (registry.py)"]
    Reg --> Py["Python AST (python_lang.py)"]
    Reg --> JS["JS/TS + Tree-sitter (javascript_lang.py)"]
    Reg --> SQL["SQL & Prisma (sql_lang.py)"]
    Reg --> Java["Java Spring/JPA (java_lang.py)"]
    Reg --> Cfg["YAML/JSON/TOML/MD/.env (config_lang.py)"]
    Py & JS & SQL & Java & Cfg --> Asm["Unified Result Assembler (assemble.py)"]
    Asm --> Graph["NetworkX Dependency Graph (graph.py)"]
    Asm --> Routes["Prefix & OpenAPI Resolver (routes.py)"]
    Asm --> Snap["SQLite Snapshots + FTS5 (database.py, search_index.py)"]
    Snap --> Impact["Impact Simulator & Diff (impact.py)"]
    Snap --> Docs["Markdown & JSON Exporter (docs_export.py)"]
    Snap --> AI["Local FTS5 / Opt-in Gemini Assistant (assistant.py)"]
```

### 3.1 Core Algorithms & Methodology

1. **Repository Ingestion & Security Isolation (`engine.py`, `scanner.py`, `core/security.py`)**:
   - **URL Validation**: Accepts only `https://github.com/<owner>/<repo>` (and `/tree/<branch>`), rejecting credentials, queries, fragments, non-GitHub hosts, and branch flags (e.g., `--upload-pack=...`).
   - **Hardened Git Clone**: Executes `git clone --depth 1 --single-branch --no-recurse-submodules` with `protocol.file.allow=never`, `protocol.ext.allow=never`, empty `core.hooksPath`, `core.fsmonitor=`, `GIT_TERMINAL_PROMPT=0`, and `shell=False`.
   - **Exclusion & Limits**: Skips `.git`, `node_modules`, `venv`, `.venv`, `__pycache__`, `dist`, `build`, symlinks, binary files (null-byte check in first 1024 bytes), minified assets (`.min.js`, `.min.css`, `.bundle.js`), and sensitive files (`.env`, `.pem`, `.key`, `id_rsa`, `credentials.json`), while allowing `.env.example`/`.env.sample` for setup intelligence. Enforces configurable file count (`2000`), per-file size (`1 MB`), total scanned size (`50 MB`), clone size (`200 MB`), clone timeout (`120s`), and analysis timeout (`180s`).
   - **Path Confinement & Secret Masking**: `safe_repo_path()` prevents traversal (`..`, absolute paths, drive letters, null bytes, symlinks). `mask_secrets()` redacts assignments matching `api_key`, `api_secret`, `secret`, `password`, `passwd`, `pwd`, `token`, `credential`, `private_key`, AWS `AKIA...` keys, PEM private keys, Bearer tokens, and URL credentials with `[REDACTED]`.

2. **Modular Language & Framework Parsers (`parsers/`)**:
   - **Python (`python_lang.py`)**: Uses Python's `ast` module to extract imports, functions, classes, base classes, direct call sites (`direct_calls`), cyclomatic complexity (`1 + branches/loops/boolean ops/comprehensions`), FastAPI `APIRouter`/`include_router` & `Depends(...)` auth/dependencies, Flask `@app.route`/`Blueprint`/`register_blueprint`, Django `urlpatterns`, SQLAlchemy `Column`/`mapped_column`/`ForeignKey`/`relationship`, Django `models.Model` fields, Pydantic `BaseModel` schemas, and `os.getenv`/`os.environ` variables.
   - **JavaScript / TypeScript (`javascript_lang.py`)**: Combines structural scanning with `tree-sitter-javascript` AST symbol extraction (`function_declaration`, `class_declaration`) to detect ES imports (`import ... from`), CommonJS `require()`, Express `app`/`Router` routes & `.use(prefix, router)` mounts, middleware/auth chains, Mongoose `Schema` & `ObjectId` `ref` relationships, React JSX/TSX components, and `axios.create({ baseURL })` / `axios.*` / `fetch()` frontend API calls with template-literal constant substitution.
   - **SQL & Prisma (`sql_lang.py`)**: Parses `CREATE TABLE` columns, `PRIMARY KEY`, `FOREIGN KEY ... REFERENCES`, `UNIQUE`, `NOT NULL`, `DEFAULT` values, and Prisma `model` blocks with `@id`, `@unique`, `@default`, and `@relation(fields: [...], references: [...])`.
   - **Java / Spring Boot (`java_lang.py`)**: Extracts `@RequestMapping` class prefixes, `@GetMapping`/`@PostMapping`/`@PutMapping`/`@PatchMapping`/`@DeleteMapping`, `@RequestBody`, and JPA `@Entity`/`@Table`/`@Id`/`@ManyToOne`/`@OneToMany` relationships.
   - **Configuration & Docs (`config_lang.py`)**: Extracts dependency lists, scripts, and runtime engines from `package.json`, `requirements.txt`, `pyproject.toml`, `docker-compose.yml`, `.env.example`, and parses `README.md` for documented endpoints, claimed technologies, CLI commands, and referenced file paths.

3. **Graph & Cross-Layer Analysis (`services/`)**:
   - **Dependency Graph (`graph.py`)**: Resolves relative Python and JS/TS imports into a `networkx.DiGraph`, separates `internal`, `stdlib`, `external`, and `unresolved` imports, detects circular imports via `nx.simple_cycles`, ranks central files via `nx.degree_centrality`, and aggregates module-level graphs.
   - **Architecture Recovery (`assemble.py`)**: Classifies files by role (`frontend`, `controller`, `service`, `model`, `database`, `middleware`, `configuration`, `repository`, `test`) and infers architectural patterns (`client-server`, `layered`, `MVC`, `web service`, `frontend application`, `library`, `modular monolith`) strictly from verified file and import edges.
   - **API & Feature Tracing (`routes.py`, `assemble.py`)**: Resolves multi-level router prefixes, links route handlers to imported service functions and ORM/DB calls, normalizes path parameters (`{id}` vs `:id`) to match frontend `axios`/`fetch` calls to backend endpoints, and marks unmatched routes as `unknown`.
   - **Execution Flows (`assemble.py`)**: Recursively expands static function calls (depth limit 3, cycle-guarded) from route handlers to services and database calls, emitting Mermaid `sequenceDiagram` definitions and explicit static-approximation disclaimers.
   - **Change Impact Simulator (`impact.py`)**: Performs BFS over the reverse dependency graph (file-level or symbol-level) to compute direct dependents, transitive dependents, reachable endpoints, frontend callers, database models, and test files, classifying potential impact as `low`, `medium`, or `high` with an explainable rationale.
   - **Evidence Model**: Every architectural node, endpoint, DB relationship, flow step, quality finding, and doc mismatch carries `evidence_status` (`verified`, `inferred`, or `unknown`), `extraction_method`, and validated `source_file` + line range.

4. **Database Schema (`models/__init__.py`, `database.py`)**:
   - `repositories`: Metadata, GitHub/sample URL, branch, commit SHA, workspace path, status, `latest_snapshot_id`.
   - `analysis_jobs`: Background job state (`queued`, `running`, `succeeded`, `failed`, `cancelled`), percentage progress, stage, message, errors.
   - `snapshots`: Versioned JSON analysis payloads (`summary_json`, `result_json`) linked to `commit_hash` for evolution comparison.
   - `chat_messages`: Persistent assistant conversation history with `mode` (`local` or `gemini`).
   - `onboarding_progress`: Per-repository checklist state (`step_id`, `completed`).
   - `code_fts`: SQLite FTS5 virtual table indexing masked repository source code for fast snippet retrieval (with `LIKE` fallback).

---

## 4. Supported Languages & Frameworks

| Category | Supported Technologies | Extraction Depth |
| --- | --- | --- |
| **Backend Languages** | Python (3.11 AST), Java (annotations) | Full AST + complexity + call graph (Python); controller/JPA annotations (Java) |
| **Frontend & Full-Stack** | JavaScript, TypeScript, JSX, TSX | Structural regex + `tree-sitter-javascript` symbols + `axios`/`fetch` tracing |
| **Schemas & Config** | SQL, Prisma, JSON, YAML, TOML, Markdown, `.env.example` | `CREATE TABLE`, Prisma models, manifests, README claims, env keys |
| **Web & ORM Frameworks** | FastAPI, Flask, Django, Express.js, React, Node.js, Axios, SQLAlchemy, Mongoose, Prisma, Spring Boot / JPA | Route prefixes, middleware/auth, schemas/models, relationships |
| **Other Languages** | Go, Ruby, PHP, Rust, C#, HTML, CSS, SCSS | File count, line count, and language detection only (explicitly marked `semantic: false`) |

---

## 5. Backend REST API Surface

Interactive Swagger documentation is available at `http://127.0.0.1:8000/docs`:

- **System & Samples**: `GET /api/health`, `GET /api/config`, `GET /api/samples`, `POST /api/samples/{sample_name}/analyze`
- **Repository Lifecycle & Jobs**: `POST /api/repositories/analyze`, `GET /api/repositories`, `GET /api/repositories/{id}`, `DELETE /api/repositories/{id}`, `POST /api/repositories/{id}/reanalyze`, `GET /api/jobs/{id}`, `POST /api/jobs/{id}/cancel`
- **Reverse Engineering Views**: `GET /api/repositories/{id}/overview`, `/architecture`, `/endpoints`, `/database`, `/dependencies`, `/flows`, `/features`, `POST /api/repositories/{id}/impact`
- **Quality, Docs, Gaps & Onboarding**: `GET /api/repositories/{id}/quality`, `/documentation-check`, `/missing-connections`, `/setup`, `GET|PUT /api/repositories/{id}/onboarding`
- **Evolution, Code, Search, Assistant & Export**: `GET /api/repositories/{id}/snapshots`, `/compare`, `/files`, `/source`, `/search`, `GET|POST /api/repositories/{id}/chat`, `GET /api/repositories/{id}/documentation`, `/export?format=md|json`

---

## 6. Frontend Pages (17 Implemented Views)

1. **Home & Repository Input** (`/`): GitHub URL validator, branch field, sample repo launcher, live job progress & cancel bar, recent repositories.
2. **Analysis Dashboard** (`/repos/:id/overview`): KPI cards, Recharts language chart, frameworks, architecture classification, entry points, findings, skipped files, limitations.
3. **Architecture Explorer** (`/repos/:id/architecture`): Interactive `@xyflow/react` layer graph, layer filters, node detail panel with source links.
4. **API Explorer** (`/repos/:id/endpoints`): Searchable/filterable endpoint table, HTTP method badges, endpoint detail drawer, Draft OpenAPI 3.0.3 JSON viewer.
5. **Database Explorer** (`/repos/:id/database`): Interactive `@xyflow/react` ER diagram (explicit vs. inferred edges), field inspector, empty-state handling.
6. **Execution Flows** (`/repos/:id/flows`): Mermaid sequence diagrams + step-by-step static call traces with line links.
7. **Feature Tracer** (`/repos/:id/features`): End-to-end `@xyflow/react` horizontal chain from frontend API call to database model.
8. **Dependency Graph** (`/repos/:id/dependencies`): Module/File view toggle, node search, circular dependency alerts, centrality ranking, manifest check, unresolved imports.
9. **Impact Simulator** (`/repos/:id/impact`): File/symbol selector, explainable low/medium/high impact rating, direct/transitive dependents, affected endpoints/models/tests.
10. **Code Explorer** (`/repos/:id/code`): Expandable file tree, FTS5 + symbol search, syntax-highlighted `CodeViewer` with line jump, file context sidebar.
11. **Quality & Security** (`/repos/:id/quality`): Severity filters, masked credential snippets, static review disclaimers, remediation tips.
12. **Docs & Gaps Check** (`/repos/:id/docs-check`): README vs. code comparison + Missing Connection Detector tab.
13. **Onboarding & Setup** (`/repos/:id/onboarding`): Persistent SQLite reading checklist + Local Setup Intelligence tab (extracted vs. suggested commands, env vars, ports).
14. **Version Comparison** (`/repos/:id/compare`): Snapshot diffing by commit hash, metric deltas, added/removed/modified files, APIs, DB, and dependencies.
15. **AI Assistant** (`/repos/:id/assistant`): Local FTS5 retrieval mode + optional Gemini opt-in checkbox with clickable source citations.
16. **Documentation** (`/repos/:id/documentation`): Mermaid architecture preview, Markdown preview, `.md` and `.json` file exports.
17. **History & Settings** (`/history`): Repository management table, configured resource/safety limits, AI status, and theme switcher.

---

## 7. Evaluation Benchmark & Test Results

### 7.1 Built-in Sample Repositories (`sample_repositories/`)

| Sample | Purpose in Evaluation |
| --- | --- |
| `fastapi_sqlalchemy` | FastAPI router prefixes, `Depends` auth, Pydantic body schemas, SQLAlchemy FKs, SQL migrations, README mismatches, `.env`/`.min.js`/`venv`/`node_modules` exclusions |
| `express_react` | Full-stack React + Axios (`axios.post` & `axios.create` baseURL) to Express mounted routers, Mongoose `Schema`, and circular imports (`a.js` ↔ `b.js`) |
| `flask_app` | Flask routes, hardcoded credential masking (`API_PASSWORD`), and unsafe SQL string formatting detection |
| `spring_java` | Basic Spring Boot `@RestController`/`@GetMapping`/`@PostMapping` and JPA `@Entity` extraction |
| `no_database` | Empty-state verification when an API service has no database schema |
| `no_api` | Library classification (`classification: "library"`) and Python circular import detection without HTTP routes |
| `malformed` | Graceful syntax-error isolation (`broken.py` fails without blocking `ok.py` symbol extraction) |
| `unsupported_lang` | File/language detection for Go and Ruby (`semantic: false`) without fabricated AST claims |

### 7.2 Verified Automated Test Results

- **Backend Unit & API Integration Suite** (`backend/tests/test_analysis.py`, `backend/tests/test_api.py`):
  - Executed `python -m pytest tests -v`: **10 passed** in `1.49s` (covering URL validation, path traversal prevention, secret masking, all 8 sample repositories, Prisma/Django inline parsing, snapshot diffing, FTS5 search, local chat, onboarding persistence, and exports).
- **Frontend Production Build**:
  - Executed `npm run build` (`vite build`): **3624 modules transformed**, exited `0` in `16.70s`.
- **Playwright End-to-End Test Suite** (`frontend/tests/e2e.spec.js`):
  - Executed `npx playwright test --reporter=list` in headless Chrome against live `uvicorn` + `vite`: **1 passed** in `29.0s`, exercising invalid URL rejection, `fastapi_sqlalchemy` across all 17 pages, `express_react` full-stack feature tracer, `no_database` empty state, and `0` runtime `pageerror`s.

---

## 8. Local Setup & Execution

### Prerequisites
- Python `3.11` or `3.12`
- Node.js `18+` / `20+` and `npm`
- `git` on `PATH`

### Backend Setup & Startup
**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**macOS / Linux:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

*(Optional)* Copy `backend/.env.example` to `backend/.env` to customize limits or set `GEMINI_API_KEY`. Local SQLite (`data/repolense.db`) and clone workspaces (`workspace/`) are created automatically.

### Frontend Setup & Startup
```bash
cd frontend
npm install
npm run dev
```

- **Frontend**: `http://localhost:5173`
- **Backend API**: `http://127.0.0.1:8000`
- **OpenAPI / Swagger Docs**: `http://127.0.0.1:8000/docs`

---

## 9. Known Limitations & Future Work

- **Static Approximation**: Dynamic route generation, reflection/metaprogramming, and runtime-computed URLs cannot be resolved statically and are labeled `inferred` or `unknown`.
- **Single-Node Local Scope**: Designed as a single-user local modular monolith (no Docker/Kubernetes/Redis/Celery) to prioritize security, simplicity, and reproducibility.
- **Future Extensions**: Dedicated `tree-sitter-typescript` AST parsing, cross-repository comparison, and client-side SVG/PNG diagram export.
