from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.endpoints import router as api_router

app = FastAPI(
    title="K-FashionTech VTON Backend API",
    description="3D 아바타 & 다각도 가상 착장 및 포즈 생성 파이프라인 API",
    version="1.0.0"
)

# Flutter 앱과의 원활한 통신을 위한 CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 해커톤 테스트 환경을 위해 모든 접근 허용
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")

@app.get("/")
def health_check():
    return {"status": "ok", "message": "VTON AI Server is Running!"}