import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.database import SessionLocal
from app.crud import raffle as raffle_crud
from app.crud import payment as payment_crud
from app.crud import withdrawal as withdrawal_crud
from app.crud import alimtalk as alimtalk_crud
from app.crud import storage as storage_crud
from app.core.throttle import purge_expired_throttles
from app.core.config import settings
from app.services import tracker
from app.routers import user, admin, raffle, point, store, storage, address, avatar_item, notice, kuji, payment, inventory, finance, review, inquiry, referral, wishlist, idea_contest, attendance, lightning, content_prize, fishing

SETTLE_INTERVAL_SECONDS = 5
# 결제 정리(결제 후 창을 닫은 주문 지급, 카드 취소 재시도)는 포트원 API를 부르므로 더 드물게
PAYMENT_SETTLE_EVERY = 6   # SETTLE_INTERVAL_SECONDS × 6 = 30초마다
# 알림톡 발송 — 응모·추첨 직후 너무 늦지 않게
ALIMTALK_SEND_EVERY = 2    # SETTLE_INTERVAL_SECONDS × 2 = 10초마다
# 탈퇴 회원의 보존 기간 지난 정보 파기 — 하루 단위 기한이라 1시간마다면 충분하다
PRIVACY_PURGE_EVERY = 720  # SETTLE_INTERVAL_SECONDS × 720 = 1시간마다
# 배송 자동 확인 — 스마트택배 조회 횟수를 아끼려고 3시간마다 (서버가 켜질 때 한 번 바로 돈다)
DELIVERY_SYNC_EVERY = 2160  # SETTLE_INTERVAL_SECONDS × 2160 = 3시간마다


def settle_raffles_once():
    db = SessionLocal()
    try:
        raffle_crud.settle_raffles(db)
    finally:
        db.close()


def settle_payments_once():
    db = SessionLocal()
    try:
        payment_crud.settle_payments(db)
    finally:
        db.close()


def purge_withdrawn_once():
    db = SessionLocal()
    try:
        withdrawal_crud.purge_expired(db)
    finally:
        db.close()


# 쌓인 알림톡을 솔라피로 보낸다 (app/crud/alimtalk.py)
def send_alimtalk_once():
    db = SessionLocal()
    try:
        alimtalk_crud.send_pending(db)
    finally:
        db.close()


def purge_alimtalk_once():
    db = SessionLocal()
    try:
        alimtalk_crud.purge_old(db)
    finally:
        db.close()


# 보관 기한(30일)이 지난 응모 당첨·쿠지 상품을 쌀포인트로 바꾼다 (app/crud/storage.py)
def convert_storage_once():
    db = SessionLocal()
    try:
        storage_crud.convert_expired_items(db)
    finally:
        db.close()


# 보관 기한 7일 전 배송신청 기한 안내 알림톡을 쌓는다 (app/crud/storage.py)
def notify_storage_deadlines_once():
    db = SessionLocal()
    try:
        storage_crud.notify_storage_deadlines(db)
    finally:
        db.close()


# 배송중인 택배를 스마트택배로 조회해 도착하면 배송 완료, 발송 10일 지나면 자동 완료 (app/crud/storage.py)
def sync_deliveries_once():
    db = SessionLocal()
    try:
        storage_crud.sync_deliveries(db, tracker.track if settings.SWEETTRACKER_API_KEY else None)
    finally:
        db.close()


# 다 지난 로그인 시도 카운터 정리 (app/core/throttle.py)
def purge_throttles_once():
    db = SessionLocal()
    try:
        purge_expired_throttles(db)
    finally:
        db.close()


# 응모 기간 만료 취소·환불과 매진 1분 뒤 자동 추첨, 결제 정리는 여기서만 처리한다.
# API 요청마다 하면 원격 DB 왕복이 쌓여 모든 화면이 느려지므로 요청 경로에서는 하지 않는다.
# (서버 프로세스가 여러 개여도 settle_raffles가 행 잠금으로 한 번만 처리한다)
async def settle_loop():
    tick = 0
    while True:
        try:
            await asyncio.to_thread(settle_raffles_once)
        except Exception:
            logging.exception("raffle settle failed")
        if tick % PAYMENT_SETTLE_EVERY == 0:
            try:
                await asyncio.to_thread(settle_payments_once)
            except Exception:
                logging.exception("payment settle failed")
        if tick % ALIMTALK_SEND_EVERY == 0:
            try:
                await asyncio.to_thread(send_alimtalk_once)
            except Exception:
                logging.exception("alimtalk send failed")
        if tick % PRIVACY_PURGE_EVERY == 0:
            try:
                await asyncio.to_thread(purge_withdrawn_once)
            except Exception:
                logging.exception("privacy purge failed")
            try:
                await asyncio.to_thread(purge_throttles_once)
            except Exception:
                logging.exception("auth throttle purge failed")
            try:
                await asyncio.to_thread(purge_alimtalk_once)
            except Exception:
                logging.exception("alimtalk purge failed")
            try:
                await asyncio.to_thread(convert_storage_once)
            except Exception:
                logging.exception("storage convert failed")
            try:
                await asyncio.to_thread(notify_storage_deadlines_once)
            except Exception:
                logging.exception("storage deadline notice failed")
        if tick % DELIVERY_SYNC_EVERY == 0:
            try:
                await asyncio.to_thread(sync_deliveries_once)
            except Exception:
                logging.exception("delivery sync failed")
        tick += 1
        await asyncio.sleep(SETTLE_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(settle_loop())
    yield
    task.cancel()


app = FastAPI(title="HavenlyLuck API", lifespan=lifespan)


# 처리 중 예상 못 한 오류 → JSON 500으로 바꾼다. CORS보다 안쪽에 둬야(아래 add_middleware보다 먼저 등록) 500 응답에도
# CORS 헤더가 붙는다 — 없으면 브라우저가 응답을 못 읽고 "Failed to fetch"(연결 실패)로만 보인다
class CatchServerErrors:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def send_wrapper(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            logging.exception("unhandled error: %s %s", scope.get("method"), scope.get("path"))
            if started:
                raise
            response = JSONResponse(status_code=500, content={"detail": "일시적인 오류가 발생했어요. 잠시 후 다시 시도해 주세요."})
            await response(scope, receive, send)


app.add_middleware(CatchServerErrors)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "https://havenlyluck-frontend.vercel.app",
        "https://havenlyluck.com",
        "https://www.havenlyluck.com",
    ],
    # 로컬 개발 — 같은 와이파이의 다른 기기에서 http://<사설 IP>:3000 으로 접속하는 경우
    allow_origin_regex=r"http://(192\.168|10|172\.(1[6-9]|2\d|3[01]))(\.\d{1,3}){2,3}:3000",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 라우터 등록
app.include_router(user.router, prefix="/users", tags=["users"])
app.include_router(admin.router, prefix="/admin", tags=["admin"])
app.include_router(raffle.router, prefix="/raffles", tags=["raffles"])
app.include_router(point.router, prefix="/points", tags=["points"])
app.include_router(store.router, prefix="/store-products", tags=["store"])
app.include_router(storage.router, prefix="/storage", tags=["storage"])
app.include_router(inventory.router, prefix="/inventory", tags=["inventory"])
app.include_router(finance.router, prefix="/finance", tags=["finance"])
app.include_router(address.router, prefix="/addresses", tags=["addresses"])
app.include_router(avatar_item.router, prefix="/avatar-items", tags=["avatar-items"])
app.include_router(notice.router, prefix="/notices", tags=["notices"])
app.include_router(kuji.router, prefix="/kuji", tags=["kuji"])
app.include_router(payment.router, prefix="/payments", tags=["payments"])
app.include_router(review.router, prefix="/reviews", tags=["reviews"])
app.include_router(inquiry.router, prefix="/inquiries", tags=["inquiries"])
app.include_router(referral.router, prefix="/referrals", tags=["referrals"])
app.include_router(wishlist.router, prefix="/wishlist", tags=["wishlist"])
app.include_router(idea_contest.router, prefix="/idea-contest", tags=["idea-contest"])
app.include_router(attendance.router, prefix="/attendance", tags=["attendance"])
app.include_router(lightning.router, prefix="/lightning", tags=["lightning"])
app.include_router(content_prize.router, prefix="/admin/content-prizes", tags=["content-prizes"])
app.include_router(fishing.router, prefix="/fishing", tags=["fishing"])
app.include_router(fishing.admin_router, prefix="/admin/fishing", tags=["fishing"])

@app.get("/server_ok")
def health_check():
    return {"status": "ok"}