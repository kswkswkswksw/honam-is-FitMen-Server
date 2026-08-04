import os
import torch
import smplx
import trimesh
import fal_client
import requests
from PIL import Image

class VirtualTryOnService:
    def __init__(self, fal_api_key: str, model_folder: str = "models"):
        self.device = torch.device("cpu")
        self.fal_api_key = fal_api_key
        os.environ["FAL_KEY"] = self.fal_api_key
        
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.output_dir = os.path.join(base_dir, "output")
        os.makedirs(self.output_dir, exist_ok=True)
        
        # SMPL 3D 모델 초기화
        absolute_model_path = os.path.join(base_dir, model_folder)
        self.smpl_model = smplx.create(
            model_path=absolute_model_path,
            model_type="smpl",
            gender="NEUTRAL",
            use_face_contour=False,
            ext="pkl"
        ).to(self.device)

    def generate_user_avatar_obj(self, betas_list: list, filename: str = "user_avatar.obj"):
        """1단계: 사용자의 체형 수치(Betas)로 3D 메쉬 파일(.obj) 생성"""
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
        
        save_path = os.path.join(self.output_dir, filename)
        mesh.export(save_path)
        print(f"📦 [1단계 완료] 3D 아바타 메쉬 생성됨: {save_path}")
        return save_path

    def request_idm_vton(self, avatar_img_path: str, garment_img_path: str):
        """2단계: Fal.ai IDM-VTON API를 호출하여 옷 입히기 수행"""
        print("🚀 [2단계 시작] Fal.ai 클라우드 서버로 피팅 요청 전송 중...")
        
        avatar_url = fal_client.upload_file(avatar_img_path)
        garment_url = fal_client.upload_file(garment_img_path)
        
        arguments = {
            "human_image_url": avatar_url,
            "garment_image_url": garment_url,
            "description": "Virtual try-on for hackathon project",
            "category": "upper-body",
            "garment_des": "Casual garment"
        }
        
        handler = fal_client.submit(
            "fal-ai/idm-vton",
            arguments=arguments,
        )
        
        print("⏳ AI가 아바타 위에 옷을 정밀하게 합성하는 중입니다 (약 3~5초)...")
        result = handler.get()
        
        output_image_url = result.get("image", {}).get("url")
        if output_image_url:
            response = requests.get(output_image_url)
            final_output_path = os.path.join(self.output_dir, "final_tryon_result.png")
            
            with open(final_output_path, "wb") as f:
                f.write(response.content)
            print(f"✨ [가상 피팅 완료!] 결과 저장 경로: {final_output_path}")
            return final_output_path
            
        return None

if __name__ == "__main__":
    # 본인의 Fal.ai API 키를 입력하세요!
    API_KEY = "NOPE"
    
    service = VirtualTryOnService(fal_api_key=API_KEY)
    
    # 1. 사용자 맞춤형 3D 아바타 생성 (키 183cm, 마른 체형 가정)
    user_betas = [1.8421, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    service.generate_user_avatar_obj(user_betas, "my_avatar.obj")
    
    # [참고] 아바타 obj 파일을 렌더링한 2D 이미지(예: avatar_front.png)와 
    # winfo_train.json에서 가져온 옷 사진 파일 경로를 아래에 넣어주세요.
    # service.request_idm_vton("output/avatar_front.png", "path/to/garment_image.jpg")