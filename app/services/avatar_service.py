"""SMPL 아바타 생성 + 앱에서 360도 돌려볼 GLB 내보내기.

run_tryon_complete.VirtualTryOnService 를 그대로 재사용한다. betas 변환식,
A-Pose 각도, 부위맵 렌더 로직이 이미 거기 있고, 둘로 갈라지면 VTON 마스크가
아바타와 어긋나므로 복제하지 않는다. 다만 output_dir 이 인스턴스 속성이라
세션마다 갈아끼워야 해서 생성 과정 전체를 락으로 감싼다(호출 자체도
서버에서 단일 스레드로 직렬화된다 - open3d 창을 여러 스레드에서 동시에
만들면 불안정하다).
"""

import sys
import threading

import numpy as np
import trimesh

from app.config import BACKEND_ROOT, SESSIONS_DIR, SMPL_MODEL_FOLDER, DEFAULT_ARM_DOWN

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# 살구색 피부톤. render_obj_to_image 의 렌더 색과 맞춘다.
SKIN_RGBA = (230, 191, 166, 255)


class AvatarService:
    def __init__(self):
        self._lock = threading.Lock()
        self._svc = None

    def _service(self):
        """SMPL 모델 로딩은 첫 요청 때 한 번만 한다."""
        if self._svc is None:
            from run_tryon_complete import VirtualTryOnService
            self._svc = VirtualTryOnService(fal_api_key="",
                                            model_folder=SMPL_MODEL_FOLDER)
        return self._svc

    def create(self, session_id, height_cm, weight_kg, gender,
               top_size, bottom_size, body_type, arm_down=DEFAULT_ARM_DOWN):
        """세션 폴더에 아바타 일습을 만든다.

        만들어지는 것:
          avatar.obj / avatar.glb          - 3D 메쉬 (glb 는 앱 360도 뷰어용)
          avatar_front.png / avatar_back.png       - VTON 입력이 될 인물 이미지
          avatar_{view}_parse.png / _keypoints.json - VTON 마스크용 정답 부위맵
        """
        out_dir = SESSIONS_DIR / session_id
        out_dir.mkdir(parents=True, exist_ok=True)

        with self._lock:
            svc = self._service()
            svc.output_dir = str(out_dir)

            betas = svc.convert_advanced_data_to_betas(
                float(height_cm), float(weight_kg), gender,
                top_size, float(bottom_size), body_type)
            obj_path = svc.generate_user_avatar_obj(betas, "avatar.obj",
                                                    arm_down=arm_down)
            svc.render_obj_to_images(obj_path, views=("front", "back"))
            svc.render_parse_and_keypoints(views=("front", "back"))

            vertices, faces, _ = svc._last_mesh
            glb_path = self._export_glb(vertices, faces, out_dir / "avatar.glb")

        return {
            "session_id": session_id,
            "dir": out_dir,
            "obj": out_dir / "avatar.obj",
            "glb": glb_path,
            "front": out_dir / "avatar_front.png",
            "back": out_dir / "avatar_back.png",
            "betas": betas,
        }

    @staticmethod
    def _export_glb(vertices, faces, path):
        """앱 3D 뷰어용 GLB. glTF 는 Y-up / +Z 정면이라 SMPL 좌표계를 그대로 쓴다.

        발바닥이 원점 높이에 오도록 내려두면 뷰어에서 바닥에 서 있는 것처럼
        보이고, 카메라 궤도 중심이 몸 중앙에 잡혀 360도 회전이 자연스럽다.
        """
        mesh = trimesh.Trimesh(vertices=np.asarray(vertices, dtype=np.float64),
                               faces=np.asarray(faces), process=False)
        mesh.apply_translation([-mesh.centroid[0],
                                -float(mesh.bounds[0][1]),
                                -mesh.centroid[2]])
        mesh.visual.vertex_colors = np.tile(
            np.array(SKIN_RGBA, dtype=np.uint8), (len(mesh.vertices), 1))
        mesh.export(str(path))
        return path


avatar_service = AvatarService()
