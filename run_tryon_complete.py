import os
import sys

import numpy as np

# 어느 디렉터리에서 실행해도 같은 폴더의 smpl_parse 를 찾을 수 있게 한다
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# smplx 가 SMPL .pkl 을 읽을 때 chumpy 를 거치는데, chumpy 는 numpy 2 에서
# 삭제된 alias(np.int 등)를 import 한다. smplx 를 import 하기 전에 복원해 둔다.
for _name, _val in [('bool', bool), ('int', int), ('float', float),
                    ('complex', complex), ('object', object),
                    ('unicode', str), ('str', str)]:
    if not hasattr(np, _name):
        setattr(np, _name, _val)

import json

import torch
import smplx
import trimesh
import fal_client
import requests
import open3d as o3d
from PIL import Image

import smpl_parse

# open3d 카메라의 set_front 값. 정면은 +Z, 후면은 -Z 에서 바라본다.
VIEW_FRONT_VECTORS = {
    "front": [0.0, 0.0, 1.0],
    "back": [0.0, 0.0, -1.0],
}

# SMPL body_pose(23관절 x 3)에서의 인덱스. 실측으로 확인한 매핑이며
# SMPL 관절 번호보다 1 작다(루트는 global_orient 가 담당).
L_SHOULDER_IDX = 15
R_SHOULDER_IDX = 16

class VirtualTryOnService:
    def __init__(self, fal_api_key: str, model_folder: str = "models"):
        self.device = torch.device("cpu")
        self.fal_api_key = fal_api_key
        os.environ["FAL_KEY"] = self.fal_api_key
        
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.output_dir = os.path.join(base_dir, "output")
        os.makedirs(self.output_dir, exist_ok=True)
        
        # render_parse_and_keypoints 가 쓰는 직전 메쉬 (vertices, faces, joints3d)
        self._last_mesh = None

        absolute_model_path = os.path.join(base_dir, model_folder)
        self.smpl_model = smplx.create(
            model_path=absolute_model_path,
            model_type="smpl",
            gender="NEUTRAL",
            use_face_contour=False,
            ext="pkl"
        ).to(self.device)

    def convert_advanced_data_to_betas(self, height_cm, weight_kg, gender, top_size, bottom_size, shape_input="보통"):
        height_m = height_cm / 100.0
        bmi = weight_kg / (height_m ** 2)
        scale_factor = (height_cm - 170.0) / 10.0
        volume_factor = (bmi - 22.0) / 3.0

        top_size_map = {'S': -1.0, 'M': 0.0, 'L': 1.0, 'XL': 2.0, 'XXL': 3.0}
        top_val = top_size_map.get(top_size.upper(), 0.0)
        bottom_val = (bottom_size - 30.0) / 2.0

        if gender.upper() == 'MALE':
            top_val += 0.5
            bottom_val -= 0.2
        elif gender.upper() == 'FEMALE':
            top_val -= 0.5
            bottom_val += 0.5

        shape_map = {"마른 체형": -1.0, "보통": 0.0, "통통한 체형": 1.0}
        shape_slider_val = shape_map.get(shape_input, 0.0)

        return [scale_factor, volume_factor, top_val, bottom_val, shape_slider_val, 0.0, 0.0, 0.0, 0.0, 0.0]

    def generate_user_avatar_obj(self, betas_list: list, filename: str = "user_avatar.obj",
                                 arm_down: float = 1.1):
        """SMPL 아바타 메쉬를 만든다.

        arm_down 은 양쪽 어깨를 z축으로 회전시켜 팔을 내리는 각도(라디안)다.
        SMPL 기본 자세는 팔이 수평인 T-Pose 인데, VTON 모델(IDM-VTON/OOTD)은
        팔을 내린 실사 인물 사진으로 학습됐기 때문에 T-Pose 를 그대로 넣으면
        상의 마스크가 팔 전체를 덮어 결과가 무너진다. 1.1rad 이면 팔이 수평에서
        약 63도 내려가 몸통과 구분되면서도 학습 분포에 가깝다.
        """
        betas = torch.tensor([betas_list], dtype=torch.float32).to(self.device)
        body_pose = torch.zeros((1, 69), dtype=torch.float32).to(self.device)

        # A-Pose 적용. 왼쪽 어깨는 음수, 오른쪽 어깨는 양수 z회전이 '내림' 방향이다.
        body_pose[0, L_SHOULDER_IDX * 3 + 2] = -arm_down
        body_pose[0, R_SHOULDER_IDX * 3 + 2] = arm_down

        global_orient = torch.zeros((1, 3), dtype=torch.float32).to(self.device)
        
        with torch.no_grad():
            output = self.smpl_model(betas=betas, body_pose=body_pose, global_orient=global_orient, return_verts=True)
            
        vertices = output.vertices.detach().cpu().numpy().squeeze()
        faces = self.smpl_model.faces
        # 부위맵/키포인트 렌더링이 같은 메쉬를 쓰도록 보관
        self._last_mesh = (vertices, faces,
                           output.joints.detach().cpu().numpy().squeeze())
        mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
        
        save_path = os.path.join(self.output_dir, filename)
        mesh.export(save_path)
        print(f"📦 [1단계 완료] 3D 아바타 메쉬 생성됨: {save_path}")
        return save_path

    def render_obj_to_image(self, obj_path: str, view: str = "front", filename: str = None):
        """아바타 메쉬를 지정한 방향에서 렌더링해 PNG 로 저장한다."""
        if view not in VIEW_FRONT_VECTORS:
            raise ValueError("view 는 {} 중 하나여야 합니다".format(list(VIEW_FRONT_VECTORS)))

        label = "정면" if view == "front" else "후면"
        print(f"📸 [자동화] 3D 아바타 {label} 렌더링 중 (피부색 적용)...")
        mesh = o3d.io.read_triangle_mesh(obj_path)
        mesh.compute_vertex_normals()
        mesh.paint_uniform_color([0.90, 0.75, 0.65]) # 살구색 피부톤

        width, height = 720, 1280
        vis = o3d.visualization.Visualizer()
        vis.create_window(width=width, height=height, visible=False)
        vis.add_geometry(mesh)

        ctr = vis.get_view_control()
        ctr.set_lookat([0.0, 0.0, 0.0])
        ctr.set_up([0.0, 1.0, 0.0])
        ctr.set_zoom(0.7)
        ctr.set_front(VIEW_FRONT_VECTORS[view])

        vis.poll_events()
        vis.update_renderer()
        out_path = os.path.join(self.output_dir, filename or f"avatar_{view}.png")
        vis.capture_screen_image(out_path, do_render=True)
        vis.destroy_window()
        print(f"✅ 아바타 {label} 이미지 저장 완료: {out_path}")
        return out_path

    def render_obj_to_images(self, obj_path: str, views=("front", "back")):
        """정면/후면을 한 번에 렌더링하고 {view: 경로} 를 돌려준다."""
        return {v: self.render_obj_to_image(obj_path, v) for v in views}

    def render_parse_and_keypoints(self, views=("front", "back")):
        """부위 세그멘테이션 맵과 2D 키포인트를 저장한다.

        VTON 쪽에서 human parsing / OpenPose 를 돌리는 대신 이 정답 데이터를
        쓰면 마스크가 정확해진다. 반드시 generate_user_avatar_obj 로 메쉬를
        만든 뒤에 호출해야 한다(같은 포즈/체형 기준이어야 정렬됨).
        """
        if self._last_mesh is None:
            raise RuntimeError("generate_user_avatar_obj 를 먼저 호출해야 합니다.")

        vertices, faces, joints3d = self._last_mesh
        labels = smpl_parse.vertex_labels(self.smpl_model)

        out = {}
        for view in views:
            label_map, cam = smpl_parse.render_part_map(
                vertices, faces, labels, view=view)
            parse_path = os.path.join(self.output_dir, f"avatar_{view}_parse.png")
            Image.fromarray(label_map, mode="L").save(parse_path)

            kps = smpl_parse.coco18_keypoints(joints3d, cam)
            kp_path = os.path.join(self.output_dir, f"avatar_{view}_keypoints.json")
            with open(kp_path, "w", encoding="utf-8") as f:
                json.dump({
                    "width": label_map.shape[1],
                    "height": label_map.shape[0],
                    "pose_keypoints_2d": kps.tolist(),
                }, f)

            covered = 100.0 * (label_map > 0).mean()
            print(f"🗺️  {view} 부위맵 저장: {parse_path} (인물 픽셀 {covered:.1f}%)")
            out[view] = {"parse": parse_path, "keypoints": kp_path}
        return out

    def render_obj_to_front_image(self, obj_path: str):
        """기존 호출부 호환용 래퍼."""
        return self.render_obj_to_image(obj_path, "front")

    def request_idm_vton(self, avatar_img_path: str, garment_img_path: str,
                         category: str = "upper_body", view: str = "front"):
        """
        앱에서 넘어온 category("upper_body" 또는 "lower_body")에 따라 독립적으로 피팅을 수행합니다.
        """
        print(f"🚀 [API 요청] {view} / 카테고리 [{category}] 가상 피팅 전송 중...")
        
        avatar_url = fal_client.upload_file(avatar_img_path)
        garment_url = fal_client.upload_file(garment_img_path)
        
        # 카테고리별 맞춤형 프롬프트 강제 지정
        if category == "lower_body":
            g_desc = "blue denim jeans, pants, worn on the lower body and legs. bottom wear."
        else:
            g_desc = "sweater, top wear, covering the upper body."
            
        arguments = {
            "human_image_url": avatar_url,
            "garment_image_url": garment_url,
            "description": "Independent virtual try-on",
            "category": category,
            "garment_des": g_desc
        }
        
        handler = fal_client.submit("fal-ai/idm-vton", arguments=arguments)
        result = handler.get()
        
        output_image_url = result.get("image", {}).get("url")
        if output_image_url:
            response = requests.get(output_image_url)
            final_output_path = os.path.join(self.output_dir, f"tryon_result_{view}_{category}.png")
            with open(final_output_path, "wb") as f:
                f.write(response.content)
            print(f"✨ [피팅 성공] 결과 저장: {final_output_path}")
            return final_output_path
        return None

if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="아바타 생성 + 정면/후면 렌더링 + 가상 피팅")
    ap.add_argument("--arm_down", type=float, default=1.1,
                    help="A-Pose 팔 내림 각도(rad). 0 이면 SMPL 기본 T-Pose")
    ap.add_argument("--render_only", action="store_true",
                    help="아바타 생성과 렌더링만 하고 fal 유료 API 는 호출하지 않음")
    args = ap.parse_args()

    # API 키는 환경변수 FAL_KEY 를 우선 사용한다 (소스에 키를 남기지 않기 위해)
    API_KEY = os.environ.get("FAL_KEY", "")
    service = VirtualTryOnService(fal_api_key=API_KEY)

    # 1. 아바타 생성 및 정면/후면 렌더링 (얼굴 합성 없음)
    smart_betas = service.convert_advanced_data_to_betas(178.0, 76.0, "FEMALE", "M", 28, "보통")
    obj_path = service.generate_user_avatar_obj(smart_betas, "my_avatar.obj",
                                                arm_down=args.arm_down)
    avatar_imgs = service.render_obj_to_images(obj_path, views=("front", "back"))
    # VTON 쪽에서 human parsing / OpenPose 대신 쓸 정답 부위맵 + 키포인트
    parse_data = service.render_parse_and_keypoints(views=("front", "back"))

    if args.render_only:
        print("\n[render_only] 렌더링까지만 수행했습니다.")
        for v, p in avatar_imgs.items():
            print(f" - {v}: {p}")
            print(f"   parse: {parse_data[v]['parse']}")
            print(f"   keypoints: {parse_data[v]['keypoints']}")
        raise SystemExit(0)

    if not API_KEY:
        raise SystemExit("FAL_KEY 환경변수가 없습니다. 설정하거나 --render_only 로 실행하세요.")

    # 의류 이미지 경로. _F/_B 는 같은 옷의 정면/후면 사진이다.
    GARMENTS = {
        "upper_body": {"front": "garment/1012381_F.jpg", "back": "garment/1012381_B.jpg"},
        "lower_body": {"front": "garment/1013046_F.jpg", "back": "garment/1013046_B.jpg"},
    }

    print("\n========================================")
    print("✨ 정면/후면 x 상·하의 독립 가상 피팅 시작")
    print("========================================")

    results = {}
    for view, avatar_img in avatar_imgs.items():
        for category, paths in GARMENTS.items():
            print(f"\n🧵 [{view} / {category}] 피팅 수행")
            results[(view, category)] = service.request_idm_vton(
                avatar_img_path=avatar_img,   # 순수 아바타 기준 (다른 피팅 결과물 아님)
                garment_img_path=paths[view],
                category=category,
                view=view,
            )

    print("\n========================================")
    print("🎉 모든 독립 피팅 완료!")
    for (view, category), path in results.items():
        print(f" - {view} / {category}: {path}")
    print("========================================")