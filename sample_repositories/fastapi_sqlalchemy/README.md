# Blog API

A small FastAPI and SQLAlchemy service used to exercise static analysis.

## Stack

- Python
- FastAPI
- SQLAlchemy
- SQLite

Framework: Django REST framework

## Endpoints

- GET /api/users/{user_id}
- POST /api/users
- GET /api/admin/stats

## Setup

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8010
```

Copy `config/local.yaml` before starting the service.
