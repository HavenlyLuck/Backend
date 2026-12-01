from pydantic import BaseModel


# 출석판 현황 — streak: 지금 판에서 채운 칸 수(0~cycle_days)
class AttendanceStatusResponse(BaseModel):
    checked_today: bool
    streak: int
    cycle_days: int
    point_reward: int    # 출석 1번마다 주는 쌀포인트
    ticket_reward: int   # cycle_days일 연속 출석하면 주는 쌀 응모권 장수


class AttendanceCheckResponse(AttendanceStatusResponse):
    point_awarded: int    # 이번 출석으로 받은 쌀포인트
    ticket_awarded: int   # 이번 출석으로 받은 쌀 응모권 (10칸째에만)
