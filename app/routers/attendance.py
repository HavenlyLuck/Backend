# app/routers/attendance.py — 출석체크 이벤트 (app/crud/attendance.py)
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.crud import attendance as attendance_crud
from app.database import get_db
from app.models.user import User
from app.schemas.attendance import AttendanceCheckResponse, AttendanceStatusResponse

router = APIRouter()


# 내 출석판 현황
@router.get("/me", response_model=AttendanceStatusResponse)
def get_my_attendance(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return attendance_crud.get_status(db, user.user_id)


# 오늘 출석 — 쌀포인트 지급, 10일 연속이면 쌀 응모권
@router.post("/check", response_model=AttendanceCheckResponse)
def check_in(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return attendance_crud.check_in(db, user.user_id)
    except attendance_crud.AttendanceError as e:
        raise HTTPException(status_code=400, detail=str(e))
