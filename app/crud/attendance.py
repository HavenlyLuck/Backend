"""
출석체크 이벤트 — 한국 날짜로 하루 한 번 출석하면 쌀포인트를 주고, 10일 연속 출석하면 쌀 응모권을 준다.
  - 어제도 출석했으면 연속 칸이 이어지고, 하루라도 빠지면 1칸부터 다시 시작한다.
  - 10칸을 다 채운 다음 날 출석은 새 판(1칸)부터.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crud import point as point_crud
from app.models.attendance import AttendanceCheck
from app.models.free_ticket import FreeTicket
from app.models.user import User

POINT_REWARD = 500   # 출석 1번마다 쌀포인트
CYCLE_DAYS = 10      # 출석판 칸 수 — 다 채우면(연속) 쌀 응모권
TICKET_REWARD = 1    # 10일 연속 출석 보상 쌀 응모권 장수
_KST = timedelta(hours=9)


class AttendanceError(Exception):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def kst_today(now: Optional[datetime] = None) -> date:
    return ((now or _utcnow()) + _KST).date()


def _last_check(db: Session, user_id: int) -> Optional[AttendanceCheck]:
    return (
        db.query(AttendanceCheck)
        .filter(AttendanceCheck.user_id == user_id)
        .order_by(AttendanceCheck.check_date.desc())
        .first()
    )


# 오늘 출석하면 몇 번째 칸이 되는지 — 어제 출석했고 판을 다 채우지 않았으면 이어서, 아니면 1
def _next_streak_day(last: Optional[AttendanceCheck], today: date) -> int:
    if last and last.check_date == today - timedelta(days=1) and last.streak_day < CYCLE_DAYS:
        return last.streak_day + 1
    return 1


# 출석판 현황 — streak: 지금 판에서 채운 칸 수(0~10). 오늘 10칸을 채웠으면 오늘은 10칸 그대로 보여준다
def get_status(db: Session, user_id: int) -> dict:
    today = kst_today()
    last = _last_check(db, user_id)
    checked_today = bool(last and last.check_date == today)
    if checked_today:
        streak = last.streak_day
    else:
        streak = _next_streak_day(last, today) - 1   # 이어지는 판이면 지금까지 채운 칸, 끊겼으면 0
    return {
        "checked_today": checked_today,
        "streak": streak,
        "cycle_days": CYCLE_DAYS,
        "point_reward": POINT_REWARD,
        "ticket_reward": TICKET_REWARD,
    }


# 오늘 출석 — 쌀포인트 지급, 10칸째면 쌀 응모권 지급. commit까지 한다. 이미 출석했으면 AttendanceError
def check_in(db: Session, user_id: int) -> dict:
    # 같은 사람이 동시에 눌러도 한 번만 — 회원 행을 잠그고, (회원, 날짜) 유일 제약으로 한 번 더 막는다
    db.query(User.user_id).filter(User.user_id == user_id).with_for_update().first()
    today = kst_today()
    last = _last_check(db, user_id)
    if last and last.check_date == today:
        db.rollback()
        raise AttendanceError("오늘은 이미 출석했어요. 내일 다시 와 주세요!")

    streak_day = _next_streak_day(last, today)
    check = AttendanceCheck(user_id=user_id, check_date=today, streak_day=streak_day, created_at=_utcnow())
    db.add(check)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AttendanceError("오늘은 이미 출석했어요. 내일 다시 와 주세요!")

    point_crud.apply_point_change(
        db, user_id=user_id, amount=POINT_REWARD, reason="attendance",
        reference_id=check.attendance_id, description=f"출석체크 {streak_day}일째",
    )
    ticket_awarded = 0
    if streak_day == CYCLE_DAYS:
        now = _utcnow()
        db.add_all(FreeTicket(user_id=user_id, kind="attendance", created_at=now) for _ in range(TICKET_REWARD))
        ticket_awarded = TICKET_REWARD
    db.commit()
    return {
        **get_status(db, user_id),
        "point_awarded": POINT_REWARD,
        "ticket_awarded": ticket_awarded,
    }
