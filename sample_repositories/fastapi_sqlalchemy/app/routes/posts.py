from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.post import Post

router = APIRouter(prefix="/posts")


@router.get("")
def list_posts(db: Session = Depends(get_db)):
    return db.query(Post).all()
