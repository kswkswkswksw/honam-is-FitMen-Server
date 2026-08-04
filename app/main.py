"""VTON AI 서버 진입점.

  python serve.py        (fashion_vton_backend 폴더에서)
또는
  python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

Node 서버(:3000)는 Claude 핏 분석 용도로 그대로 두고, 앱은 아바타/피팅만
이 서버(:8000)로 호출한다.
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.endpoints import router as api_router, VTON_POOL
from app.config import SESSIONS_DIR
from app.services.vton_service import vton_service

log = logging.getLogger("vton")

app = FastAPI(
    title="K-FashionTech VTON Backend API",
    description="SMPL 3D 아바타 생성 + OOTDiffusion 정면/후면 가상 피팅 API",
    version="2.0.0",
)

# 앱(Flutter/네이티브)에서 로컬 IP 로 직접 붙기 때문에 전부 허용한다
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")

# 세션 산출물(GLB / 렌더 / 피팅 결과)을 그대로 정적 서빙한다.
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(SESSIONS_DIR)), name="static")


@app.on_event("startup")
def preload_models():
    """OOTD 가중치 로딩은 30초 이상 걸린다. 첫 피팅 요청이 기다리지 않도록
    기동 직후 VTON 워커 스레드에서 미리 올려 둔다(추론과 같은 스레드여야
    CUDA 컨텍스트가 일관된다)."""
    def _load():
        try:
            vton_service.load()
            log.warning("OOTD 모델 로딩 완료 - 피팅 요청 준비됨")
        except Exception as e:
            log.error("OOTD 모델 로딩 실패: %s: %s", type(e).__name__, e)

    VTON_POOL.submit(_load)


@app.get("/")
def health_check():
    return {
        "status": "ok",
        "message": "VTON AI Server is Running!",
        "vton_model_loaded": vton_service.ready,
    }
