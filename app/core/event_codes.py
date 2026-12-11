# 회원가입 이벤트 코드 — 인플루언서 홍보용.
# 가입할 때 이벤트 코드를 넣으면 쌀 응모권 1장을 보관함에 넣는다 (가입은 계정당 한 번이라 코드도 한 번).
# 어떤 코드로 가입했는지는 users.signup_event_code에 남는다 — 인플루언서별 가입 수는 그 열로 센다.
#
# 코드 추가 · 수정: 아래 표에 한 줄. 코드는 대문자 영문 · 숫자 4~12자 (입력은 대소문자 구분 없이 받는다)
#   name  : 누구에게 준 코드인지 (관리용 메모 — 화면에는 안 보인다)
#   until : 마지막 날 (한국 날짜, 그날 23:59까지). None이면 기한 없음
#   active: False면 바로 막힌다 (넣으면 "끝난 이벤트 코드예요")
from datetime import date, datetime, timedelta, timezone
from typing import Optional

EVENT_CODES: dict[str, dict] = {
    "GOODLUCK1": {"name": "인플루언서 1", "until": None, "active": True},
    "GOODLUCK2": {"name": "인플루언서 2", "until": None, "active": True},
    "GOODLUCK3": {"name": "인플루언서 3", "until": None, "active": True},
    "GOODLUCK4": {"name": "인플루언서 4", "until": None, "active": True},
    "GOODLUCK5": {"name": "인플루언서 5", "until": None, "active": True},
}

KST = timezone(timedelta(hours=9))


class EventCodeError(Exception):
    pass


def normalize(code: Optional[str]) -> str:
    return (code or "").strip().upper()


# 쓸 수 있는 코드면 정리된 코드를 돌려주고, 아니면 EventCodeError
def resolve(code: str) -> str:
    key = normalize(code)
    info = EVENT_CODES.get(key)
    if info is None:
        raise EventCodeError("이벤트 코드가 맞지 않아요. 다시 확인해 주세요")
    until = info.get("until")
    if not info.get("active", True) or (until and datetime.now(KST).date() > date.fromisoformat(until)):
        raise EventCodeError("끝난 이벤트 코드예요")
    return key
