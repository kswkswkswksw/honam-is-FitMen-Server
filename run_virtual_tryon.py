import os
import torch
import smplx
import trimesh
import numpy as np

# 앞서 만든 파서 클래스 임포트 (또는 같은 파일에 포함)
from vton_pipeline import VTONDataParser

class IntegratedTryOnPipeline:
    def __init__(self, model_folder: str = "models"):
        self.device = torch.device("cpu")
        print(f"[{self.device}] 장치에서 통합 가상 피팅 파이프라인을 가동합니다...")
        
        base_dir = os.path.dirname(os.path.abspath(__file__))
        absolute_model_path = os.path.join(base_dir, model_folder)
        self.output_dir = os.path.join(base_dir, "output")
        os.makedirs(self.output_dir, exist_ok=True)
        
        # 1. SMPL 3D 아바타 모델 로드
        self.smpl_model = smplx.create(
            model_path=absolute_model_path,
            model_type="smpl",
            gender="NEUTRAL",
            use_face_contour=False,
            ext="pkl"
        ).to(self.device)
        
        # 2. 의류 메타데이터 파서 로드
        self.parser = VTONDataParser("winfo_train.json")

    def create_user_avatar(self, betas_list: list, height_filename: str = "user_avatar.obj"):
        """
        사용자의 키/체형 Beta 수치로 3D 아바타 메쉬를 생성합니다.
        """
        betas = torch.tensor([betas_list], dtype=torch.float32).to(self.device)
        body_pose = torch.zeros((1, 69), dtype=torch.float32).to(self.device)
        global_orient = torch.zeros((1, 3), dtype=torch.float32).to(self.device)
        
        with torch.no_grad():
            output = self.smpl_model(
                betas=betas,
                body_pose=body_pose,
                global_orient=global_orient,
                return_verts=True
            )
            
        vertices = output.vertices.detach().cpu().numpy().squeeze()
        faces = self.smpl_model.faces
        mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
        
        save_path = os.path.join(self.output_dir, height_filename)
        mesh.export(save_path)
        print(f"📦 맞춤형 3D 아바타 메쉬 생성 완료: {save_path}")
        return mesh

    def process_tryon_request(self, target_wearing_img: str, user_betas: list):
        """
        [통합 프로세스] 
        1. 사용자 맞춤형 3D/2D 아바타 생성
        2. winfo_train.json에서 해당 착장의 상하의 ID 조회
        3. 가상 피팅 AI(IDM-VTON 등)로 이미지와 옷 데이터 전송 준비 완료!
        """
        print(f"\n🚀 가상 피팅 요청 처리 시작 (기준 이미지: {target_wearing_img})")
        
        # 1. 메타데이터에서 의류 ID 조회
        outfit_info = self.parser.get_outfit_info(target_wearing_img)
        if not outfit_info:
            print(f"❌ 에러: [{target_wearing_img}]에 대한 의류 메타데이터를 찾을 수 없습니다.")
            return
            
        print(f"👚 매칭된 상의 ID: {outfit_info.get('main_top')}")
        print(f"👖 매칭된 하의 ID: {outfit_info.get('bottom')}")
        
        # 2. 사용자 맞춤 아바타 생성
        avatar_mesh = self.create_user_avatar(user_betas, "custom_user_avatar.obj")
        
        print("\n✨ [준비 완료] 생성된 사용자 아바타와 조회된 의류 데이터를 가상 피팅 AI 엔진으로 전달합니다!")
        # 👉 이 단계에서 추출한 아바타 이미지 경로와 의류 이미지 경로를 IDM-VTON API(또는 로컬 모델)로 넘겨주시면 됩니다!

if __name__ == "__main__":
    pipeline = IntegratedTryOnPipeline(model_folder="models")
    
    # [테스트 실행] 
    # 1) winfo_train.json에 있는 실제 샘플 사진 지정[cite: 5]
    sample_image = "1008_A001_000.jpg"[cite: 5]
    # 2) 임의의 체형 Beta 수치 지정 (마른 체형 183cm 가정)
    dummy_betas = [1.8421, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    
    pipeline.process_tryon_request(sample_image, dummy_betas)