# 상품 상세 사진 (응모 상품 · 상점 상품 공통) — 대표 사진(image_url) 말고 "사진 더 보기"에 나오는 사진들.
# gallery_urls(JSON 리스트)에 순서대로 둔다. 빼거나 바꾼 사진 파일은 Cloudinary에서 지우지 않는다
# (상점 상품에서 열린 전환 모금 응모가 같은 주소를 같이 쓰고 있을 수 있어서)
from fastapi import HTTPException, UploadFile

from app.services.cloudinary import upload_image

MAX_GALLERY = 10


def _check_image(file: UploadFile) -> None:
    if not (file.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="사진 파일만 올릴 수 있어요")


def replace_main_image(product, file: UploadFile, folder: str) -> None:
    _check_image(file)
    product.image_url = upload_image(file, folder=folder)


def add_images(product, files: list[UploadFile], folder: str) -> None:
    current = list(product.gallery_urls or [])
    if not files:
        raise HTTPException(status_code=400, detail="올릴 사진을 골라 주세요")
    if len(current) + len(files) > MAX_GALLERY:
        raise HTTPException(status_code=400, detail=f"상세 사진은 {MAX_GALLERY}장까지 올릴 수 있어요 (지금 {len(current)}장)")
    for f in files:
        _check_image(f)
    # 새 리스트를 넣어야 SQLAlchemy가 JSON 칸이 바뀐 걸 안다
    product.gallery_urls = current + [upload_image(f, folder=folder) for f in files]


# 순서 바꾸기 · 빼기 — 지금 있는 사진 주소만, 겹치지 않게 받는다 (새 주소를 끼워 넣지 못하게)
def set_order(product, urls: list[str]) -> None:
    current = list(product.gallery_urls or [])
    if len(set(urls)) != len(urls) or not set(urls) <= set(current):
        raise HTTPException(status_code=409, detail="사진 목록이 바뀌었어요. 새로고침한 뒤 다시 해 주세요")
    product.gallery_urls = urls or None


def gallery_of(product) -> list[str]:
    return list(getattr(product, "gallery_urls", None) or [])

