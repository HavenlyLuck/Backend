from pydantic import BaseModel, Field


# 상세 사진 순서 바꾸기 · 빼기 — 남길 사진 주소를 보여 줄 순서대로
class GalleryOrderRequest(BaseModel):
    urls: list[str] = Field(default_factory=list, max_length=10)
