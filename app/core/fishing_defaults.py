"""
구름 낚시 기본 설정 — 관리자가 "상품 게시 > 컨텐츠 > 구름 낚시"에서 저장하기 전까지 쓰는 값.
저장하면 DB(fishing_tiers)가 이 값을 대신한다. 확률은 백만분율 정수(ppm)로 적는다 — 1% = 10,000, 0.1% = 1,000.
등급 순서는 높은 것부터. 합계가 정확히 1,000,000이 아니면 서버가 시작을 거부한다.

  reward_kind: point(쌀포인트 reward_amount P) · ticket(쌀 응모권 reward_amount장) · goods(등록 상품 catalog_item_id 1개)
  season_stock: 이번 시즌에 낚일 수 있는 마리 수 (None = 제한 없음). 0이 되면 구름 낚시가 "상품 준비 중"으로 닫힌다
"""

FISHING_PRICE = 1000          # 한 번 던지기 (원 · 쌀포인트 결제를 켜면 P)
FISHING_TICKET_PRICE = 1      # 쌀 응모권 결제를 켜면 한 번에 쓰는 장수
TEASE_PERCENT = 45            # A 이상일 때 처음엔 B 색으로 보였다가 진짜 색으로 바뀌는 연출 확률(%) — 위로만 바뀐다
PPM = 1_000_000

TIER_ORDER = ("SS", "S", "A+", "A", "B", "C")

DEFAULT_TIERS = [
    {"tier": "SS", "fish_name": "운룡",        "reward_kind": "goods",  "reward_amount": 1,    "reward_name": "루피 피규어",  "weight_ppm": 1_000,   "season_stock": 1},
    {"tier": "S",  "fish_name": "황금 번개어", "reward_kind": "goods",  "reward_amount": 1,    "reward_name": "피규어",       "weight_ppm": 9_000,   "season_stock": None},
    {"tier": "A+", "fish_name": "뭔가 하려던 구름", "reward_kind": "ticket", "reward_amount": 3, "reward_name": None,     "weight_ppm": 40_000,  "season_stock": None},
    {"tier": "A",  "fish_name": "천둥 잉어",   "reward_kind": "ticket", "reward_amount": 2,    "reward_name": None,           "weight_ppm": 150_000,  "season_stock": None},
    {"tier": "B",  "fish_name": "빗방울 붕어", "reward_kind": "ticket", "reward_amount": 1,    "reward_name": None,           "weight_ppm": 600_000, "season_stock": None},
    {"tier": "C",  "fish_name": "구름 송사리", "reward_kind": "point",  "reward_amount": 1000, "reward_name": None,           "weight_ppm": 200_000, "season_stock": None},
]
