"""OOTDiffusion 으로 아바타에 상·하의를 입히는 서비스.

OOTDiffusion/run/run_fullbody.py 의 함수를 그대로 불러 쓴다(서브프로세스가
아니라 임포트). 모델을 프로세스에 한 번만 올려두고 재사용해야 요청마다
30초 넘는 로딩을 피할 수 있기 때문이다.

CUDA 컨텍스트와 VRAM 을 안전하게 쓰기 위해 추론은 서버에서 단일 워커
스레드로 직렬화한다(endpoints.py 의 VTON_POOL).
"""

import sys
import threading

from PIL import Image

from app.config import (OOTD_ROOT, DEFAULT_STEPS, DEFAULT_SCALE, DEFAULT_SEED,
                        DEFAULT_CANDIDATES, TOP_HEM)

_fb = None          # run_fullbody 모듈
_fb_lock = threading.Lock()


def _run_fullbody():
    """run_fullbody 임포트는 무겁다(diffusers/tensorflow). 실제로 쓸 때 한 번만."""
    global _fb
    with _fb_lock:
        if _fb is None:
            for p in (str(OOTD_ROOT), str(OOTD_ROOT / "run")):
                if p not in sys.path:
                    sys.path.insert(0, p)
            import run_fullbody
            _fb = run_fullbody
    return _fb


class VtonService:
    def __init__(self):
        self._model = None
        self._lock = threading.Lock()

    @property
    def ready(self):
        return self._model is not None

    def load(self, gpu_id=0):
        """OOTD 가중치를 VRAM 에 올린다. 서버 기동 시 미리 호출해 둔다."""
        with self._lock:
            if self._model is None:
                fb = _run_fullbody()
                self._model = fb.OOTDiffusionDC(gpu_id)
        return self._model

    def run(self, session_dir, garments, out_dir, progress=None,
            steps=DEFAULT_STEPS, scale=DEFAULT_SCALE, seed=DEFAULT_SEED,
            candidates=DEFAULT_CANDIDATES):
        """아바타에 옷을 입혀 뷰별 최종 이미지를 만든다.

        garments 는 {"front": {"bottom": path, "top": path}, "back": {...}} 형태.
        하의 -> 상의 순서로 누적 합성한다. 이 순서여야 상의 마스크가 이미 입혀진
        하의를 보호 영역으로 잡는다(run_fullbody.py 상단 주석 참고).
        """
        fb = _run_fullbody()
        model = self.load()

        views = [v for v in ("front", "back") if garments.get(v)]
        total = sum(len(garments[v]) for v in views)
        out_dir.mkdir(parents=True, exist_ok=True)

        done = 0
        results = {}
        for view in views:
            person_path = session_dir / "avatar_{}.png".format(view)
            person = Image.open(person_path).convert("RGB").resize(fb.GARM_SIZE)

            # human parsing / OpenPose 추정 대신 SMPL 에서 렌더한 정답 부위맵을 쓴다
            keypoints, base_parse = fb.load_smpl_pose_parse(session_dir, view)

            for part in ("bottom", "top"):
                garment_path = garments[view].get(part)
                if not garment_path:
                    continue

                label = "{} {}".format("정면" if view == "front" else "후면",
                                       "하의" if part == "bottom" else "상의")
                if progress:
                    progress("{} 합성 중".format(label), done, total)

                garment = fb.autocrop_garment(str(garment_path))
                model_parse = (fb.extend_top_hem(base_parse, TOP_HEM)
                               if part == "top" else base_parse)

                person, _masked = fb.wear(
                    model, person, garment, part, keypoints, model_parse,
                    steps, scale, seed,
                    sleeve_limit=0.0,        # 정답 부위맵을 쓰면 소매 제한은 불필요
                    fill_arms=True,
                    arm_mask="full",
                    pixel_composite=True,    # 마스크 밖은 원본 픽셀 유지 (VAE 열화 방지)
                    dilate_px=4, feather_px=2, silhouette_pad=60,
                    saturation_min=0.20, edge_keep=12,
                    candidates=candidates,
                )
                done += 1

            final_path = out_dir / "final_{}.png".format(view)
            person.save(final_path)
            results[view] = final_path

        if progress:
            progress("완료", done, total)
        return results


vton_service = VtonService()
