from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models.user import User
from app.schemas import UserCreate
from app.services.users import create_user

router = APIRouter(prefix="/users")


@router.get("/{user_id}")
def get_user(user_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return db.query(User).filter(User.id == user_id).first()


@router.post("", status_code=201)
def post_user(payload: UserCreate, db: Session = Depends(get_db)):
    return create_user(db, payload)
