from datetime import datetime, timezone

from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, UniqueConstraint
from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# 출석체크 1번 — 한국 날짜로 하루에 한 번 (app/crud/attendance.py)
#   check_date: 출석한 한국 날짜
#   streak_day: 10칸 출석판에서 몇 번째 칸인지 (1~10). 어제도 출석했으면 이어지고, 빠지면 1부터 다시.
#               10번째 칸을 채우면(10일 연속) 쌀 응모권을 주고, 다음 출석은 1부터 새 판
class AttendanceCheck(Base):
    __tablename__ = "attendance_checks"
    __table_args__ = (UniqueConstraint("user_id", "check_date", name="uq_attendance_user_date"),)
    attendance_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id       = Column(Integer, ForeignKey("users.user_id"), nullable=False, index=True)
    check_date    = Column(Date, nullable=False)
    streak_day    = Column(Integer, nullable=False)
    created_at    = Column(DateTime, nullable=False, default=_utcnow)
