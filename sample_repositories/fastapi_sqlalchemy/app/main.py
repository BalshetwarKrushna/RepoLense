from fastapi import FastAPI

from app.routes.posts import router as posts_router
from app.routes.users import router as users_router

app = FastAPI(title="Blog API")
app.include_router(users_router, prefix="/api")
app.include_router(posts_router, prefix="/api")
