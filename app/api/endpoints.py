"""앱이 호출하는 REST API.

  POST /api/v1/avatar          신체 스펙 -> 아바타 생성 시작 (session_id 즉시 반환)
  GET  /api/v1/avatar/{sid}    생성 진행 상황 / GLB·렌더 이미지 URL
  POST /api/v1/tryon           옷 사진 업로드 -> 피팅 작업 시작 (job_id 반환)
  GET  /api/v1/tryon/{job_id}  피팅 진행 상황 / 결과 이미지 URL
  GET  /api/v1/status          모델 로딩 상태

아바타 생성(약 30초)과 피팅(수 분) 모두 POST 는 즉시 반환하고 앱이 GET 으로
폴링한다. 휴대폰 네트워크가 수십 초짜리 응답을 기다리는 동안 연결을 끊어버려
서버는 성공했는데 앱에는 'Failed to fetch' 로 보이는 문제가 있었다.
"""

import shutil
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from app.config import (SESSIONS_DIR, DEFAULT_ARM_DOWN, DEFAULT_STEPS,
                        DEFAULT_SCALE, DEFAULT_SEED, DEFAULT_CANDIDATES)
from app.jobs import job_store, PENDING, RUNNING, DONE, ERROR
from app.services.avatar_service import avatar_service
from app.services.vton_service import vton_service

router = APIRouter()

# open3d 창 생성과 CUDA 추론은 각각 한 스레드에서만 하도록 직렬화한다.
# 여러 스레드가 동시에 GPU 를 쓰면 VRAM 이 터지거나 open3d 가 죽는다.
AVATAR_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="avatar")
VTON_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vton")

# 아바타 생성 진행 상태. 완료 여부는 파일 존재로 판정하므로 여기엔
# '생성 중'과 '실패 사유'만 담는다(서버를 재시작해도 완성된 세션은 살아 있다).
_avatar_lock = threading.Lock()
_avatar_building = set()
_avatar_errors = {}


def _url(request: Request, path: str) -> str:
    """앱이 그대로 쓸 수 있는 절대 URL 로 만든다."""
    return str(request.base_url).rstrip("/") + path


def _check_session_id(session_id: str):
    # 경로 조작 방지: 세션 id 는 hex 만 허용한다
    if not session_id or not all(c in "0123456789abcdef" for c in session_id):
        raise HTTPException(
            status_code=400,
            detail="session_id 형식이 잘못됐습니다(받은 값: '{}'). "
                   "먼저 POST /api/v1/avatar 를 호출해 받은 session_id 를 그대로 넣으세요."
                   .format(session_id))
    return SESSIONS_DIR / session_id


def _avatar_ready(session_dir):
    """아바타 일습이 다 만들어졌는지. 마지막에 쓰이는 파일까지 확인한다."""
    return all((session_dir / f).exists() for f in
               ("avatar.glb", "avatar_front.png", "avatar_back.png",
                "avatar_front_parse.png", "avatar_back_parse.png"))


def _session_dir(session_id: str):
    """피팅에 쓸 수 있는(= 완성된) 세션 폴더를 돌려준다."""
    d = _check_session_id(session_id)
    if _avatar_ready(d):
        return d

    with _avatar_lock:
        building = session_id in _avatar_building
        error = _avatar_errors.get(session_id)
    if building:
        raise HTTPException(
            status_code=409,
            detail="아바타를 아직 만드는 중입니다. GET /api/v1/avatar/{} 로 "
                   "status 가 ready 가 될 때까지 기다린 뒤 다시 호출하세요.".format(session_id))
    if error:
        raise HTTPException(status_code=500, detail="아바타 생성에 실패한 세션입니다: " + error)
    raise HTTPException(
        status_code=404,
        detail="session_id '{}' 에 해당하는 아바타가 없습니다. "
               "POST /api/v1/avatar 를 먼저 호출하세요.".format(session_id))


def _avatar_payload(request: Request, session_id: str):
    base = "/static/{}".format(session_id)
    return {
        "session_id": session_id,
        "status": "ready",
        "model_url": _url(request, base + "/avatar.glb"),
        "model_format": "glb",
        "obj_url": _url(request, base + "/avatar.obj"),
        "front_image_url": _url(request, base + "/avatar_front.png"),
        "back_image_url": _url(request, base + "/avatar_back.png"),
    }


class AvatarRequest(BaseModel):
    height_cm: float = 178.0
    weight_kg: float = 76.0
    gender: str = "FEMALE"          # MALE / FEMALE / NEUTRAL
    top_size: str = "M"             # S / M / L / XL / XXL
    bottom_size: float = 28.0       # 인치
    body_type: str = "보통"          # 마른 체형 / 보통 / 통통한 체형
    arm_down: float = DEFAULT_ARM_DOWN


@router.get("/status")
def status():
    """OOTD 모델이 VRAM 에 올라왔는지. false 면 첫 피팅에 로딩 시간이 더 걸린다."""
    return {"vton_model_loaded": vton_service.ready}


@router.post("/avatar", status_code=202)
def create_avatar(req: AvatarRequest, request: Request):
    """아바타 생성을 시작하고 즉시 session_id 를 돌려준다.

    실제 생성(open3d 렌더 4회)은 30초쯤 걸린다. 그 시간을 HTTP 요청으로
    붙잡고 있으면 휴대폰 네트워크가 연결을 끊어 'Failed to fetch' 가 난다.
    앱은 GET /api/v1/avatar/{session_id} 를 폴링해서 ready 를 기다린다.
    """
    session_id = uuid.uuid4().hex[:12]

    with _avatar_lock:
        _avatar_building.add(session_id)

    def work():
        try:
            avatar_service.create(
                session_id,
                height_cm=req.height_cm, weight_kg=req.weight_kg,
                gender=req.gender, top_size=req.top_size,
                bottom_size=req.bottom_size, body_type=req.body_type,
                arm_down=req.arm_down)
        except Exception as e:
            with _avatar_lock:
                _avatar_errors[session_id] = "{}: {}".format(type(e).__name__, e)
        finally:
            with _avatar_lock:
                _avatar_building.discard(session_id)

    AVATAR_POOL.submit(work)

    return {
        "session_id": session_id,
        "status": "building",
        "status_url": _url(request, "/api/v1/avatar/{}".format(session_id)),
        "poll_interval_sec": 2,
        "estimated_sec": 30,
    }


@router.get("/avatar/{session_id}")
def get_avatar(session_id: str, request: Request):
    """아바타 생성 상태. status 가 ready 가 되면 model_url 등이 채워진다."""
    d = _check_session_id(session_id)

    if _avatar_ready(d):
        return _avatar_payload(request, session_id)

    with _avatar_lock:
        building = session_id in _avatar_building
        error = _avatar_errors.get(session_id)

    if building:
        return {"session_id": session_id, "status": "building", "error": None,
                "model_url": None, "front_image_url": None, "back_image_url": None}
    if error:
        return {"session_id": session_id, "status": "error", "error": error,
                "model_url": None, "front_image_url": None, "back_image_url": None}
    raise HTTPException(
        status_code=404,
        detail="session_id '{}' 에 해당하는 아바타가 없습니다. "
               "POST /api/v1/avatar 를 먼저 호출하세요.".format(session_id))


def _save_upload(upload: UploadFile, dest):
    with open(dest, "wb") as f:
        shutil.copyfileobj(upload.file, f)
    return dest


@router.post("/tryon", status_code=202)
async def start_tryon(
    request: Request,
    session_id: str = Form(..., description="POST /api/v1/avatar 로 받은 값"),
    top_front: UploadFile = File(None, description="상의 정면 사진"),
    top_back: UploadFile = File(None, description="상의 후면 사진(없으면 정면 재사용)"),
    bottom_front: UploadFile = File(None, description="하의 정면 사진"),
    bottom_back: UploadFile = File(None, description="하의 후면 사진(없으면 정면 재사용)"),
    views: str = Form("front,back", description="front / back / front,back"),
    steps: int = Form(DEFAULT_STEPS),
    scale: float = Form(DEFAULT_SCALE),
    seed: int = Form(DEFAULT_SEED),
    candidates: int = Form(DEFAULT_CANDIDATES,
                           description="후보 생성 수. 클수록 품질 안정, 시간 비례 증가"),
):
    """옷 사진을 올려 피팅을 시작한다. 즉시 job_id 를 돌려주고 백그라운드로 돈다."""
    session_dir = _session_dir(session_id)

    if top_front is None and bottom_front is None:
        raise HTTPException(status_code=400,
                            detail="top_front 또는 bottom_front 중 하나는 필요합니다.")

    want_views = [v.strip() for v in views.split(",") if v.strip() in ("front", "back")]
    if not want_views:
        raise HTTPException(status_code=400, detail="views 는 front / back 이어야 합니다.")

    job_id = job_store.create(session_id)
    garment_dir = session_dir / "garments" / job_id
    garment_dir.mkdir(parents=True, exist_ok=True)

    saved = {}
    for name, upload in (("top_front", top_front), ("top_back", top_back),
                         ("bottom_front", bottom_front), ("bottom_back", bottom_back)):
        if upload is not None and upload.filename:
            saved[name] = _save_upload(upload, garment_dir / "{}.jpg".format(name))

    # 후면 사진이 없으면 정면 사진으로 대체한다(뒤태 전용 컷이 없는 상품이 많다)
    garments = {}
    for view in want_views:
        per_view = {}
        for part in ("top", "bottom"):
            path = saved.get("{}_{}".format(part, view)) or saved.get("{}_front".format(part))
            if path:
                per_view[part] = path
        if per_view:
            garments[view] = per_view

    out_dir = session_dir / "results" / job_id

    def progress(message, done, total):
        job_store.update(job_id, status=RUNNING, message=message,
                         progress=round(done / max(total, 1), 3))

    def work():
        try:
            job_store.update(job_id, status=RUNNING, message="모델 준비 중")
            results = vton_service.run(session_dir, garments, out_dir,
                                       progress=progress, steps=steps, scale=scale,
                                       seed=seed, candidates=candidates)
            urls = {v: "/static/{}/results/{}/{}".format(session_id, job_id, p.name)
                    for v, p in results.items()}
            job_store.update(job_id, status=DONE, message="완료", progress=1.0,
                             result=urls)
        except Exception as e:
            job_store.update(job_id, status=ERROR, message="실패",
                             error="{}: {}".format(type(e).__name__, e))

    VTON_POOL.submit(work)

    return {
        "job_id": job_id,
        "status": PENDING,
        "status_url": _url(request, "/api/v1/tryon/{}".format(job_id)),
        "views": list(garments.keys()),
        "poll_interval_sec": 3,
    }


@router.get("/tryon/{job_id}")
def get_tryon(job_id: str, request: Request):
    job = job_store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")

    payload = {
        "job_id": job["job_id"],
        "session_id": job["session_id"],
        "status": job["status"],
        "message": job["message"],
        "progress": job["progress"],
        "error": job["error"],
        "front_image_url": None,
        "back_image_url": None,
    }
    for view in ("front", "back"):
        path = job["result"].get(view)
        if path:
            payload["{}_image_url".format(view)] = _url(request, path)
    return payload
