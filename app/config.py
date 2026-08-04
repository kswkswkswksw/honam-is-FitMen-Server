"""서버 전역 경로와 기본값.

OOTDiffusion 저장소는 이 백엔드와 별도 폴더에 있다. 위치를 옮겼다면
환경변수 OOTD_ROOT 로 지정하면 된다.
"""

import os
from pathlib import Path

BACKEND_ROOT = Path(__file__).absolute().parents[1]      # C:/Users/USER/fashion_vton_backend
OOTD_ROOT = Path(os.environ.get("OOTD_ROOT", str(BACKEND_ROOT.parent / "OOTDiffusion")))

# 세션(= 아바타 1개) 별 산출물 폴더. /static 으로 그대로 서빙된다.
SESSIONS_DIR = BACKEND_ROOT / "sessions"

# smplx.create 에 넘길 SMPL 모델 폴더 (BACKEND_ROOT 기준 상대명)
SMPL_MODEL_FOLDER = "models"

# SMPL 기본 T-Pose 는 팔이 수평이라 VTON 결과가 무너진다. 1.1rad 이면 팔이
# 약 63도 내려가 학습 분포에 가까워진다 (run_tryon_complete.py 주석 참고).
DEFAULT_ARM_DOWN = 1.1

# OOTD 추론 기본값. run_fullbody.py 의 CLI 기본값과 맞춰 둔다.
DEFAULT_STEPS = 20
DEFAULT_SCALE = 2.0
DEFAULT_SEED = 7
# 후보를 여러 개 뽑아 옷 색에서 벗어난 픽셀이 가장 적은 것을 고른다.
# 3 이면 품질이 가장 안정적이지만 그만큼 시간이 3배다. 앱 응답성을 위해 2.
DEFAULT_CANDIDATES = 2
# 상의 밑단을 골반 영역의 몇 비율까지 내릴지 (0 이면 허리선에서 잘린다)
TOP_HEM = 0.55

HOST = "0.0.0.0"
PORT = int(os.environ.get("VTON_PORT", "8000"))
