import os
import torch
import smplx
import trimesh
import numpy as np
import pyrender
import matplotlib.pyplot as plt

class SMPLAvatarGenerator:
    def __init__(self, model_folder: str = "models"):
        self.device = torch.device("cpu")
        print(f"[{self.device}] 장치에서 3D 아바타 생성 공장을 가동합니다...")
        
        # 1. 파일이 있는 현재 위치를 기준으로 절대 경로를 설정합니다.
        self.base_dir = os.path.dirname(os.path.abspath(__file__))
        absolute_model_path = os.path.join(self.base_dir, model_folder)
        
        # 2. output 폴더 역시 절대 경로로 지정하여 길을 잃지 않게 만듭니다.
        self.output_dir = os.path.join(self.base_dir, "output")
        os.makedirs(self.output_dir, exist_ok=True)
        print(f"📂 파일이 저장될 폴더 위치: {self.output_dir}")
        
        self.smpl_model = smplx.create(
            model_path=absolute_model_path,
            model_type="smpl",
            gender="NEUTRAL",
            use_face_contour=False,
            ext="pkl"
        ).to(self.device)
        
    def generate_mesh(self, betas_list: list, output_filename: str = "my_avatar.obj"):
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
        
        # 👇 확실한 절대 경로(self.output_dir)에 obj 파일을 저장합니다!
        save_path = os.path.join(self.output_dir, output_filename)
        mesh.export(save_path)
        print(f"📦 3D 아바타 파일 생성 완료: {save_path}")
        
        return mesh

    def render_mesh_to_image(self, mesh: trimesh.Trimesh, output_img_name: str = "avatar_front.png"):
        mesh_render = pyrender.Mesh.from_trimesh(mesh, smooth=True)
        scene = pyrender.Scene(bg_color=[255, 255, 255, 255], ambient_light=[0.3, 0.3, 0.3])
        scene.add(mesh_render)
        
        camera = pyrender.PerspectiveCamera(yfov=np.pi / 3.0, aspectRatio=1.0)
        camera_pose = np.array([
            [1.0,  0.0,  0.0,  0.0],
            [0.0,  1.0,  0.0, -0.2],
            [0.0,  0.0,  1.0,  2.2],
            [0.0,  0.0,  0.0,  1.0]
        ])
        scene.add(camera, pose=camera_pose)
        
        light = pyrender.DirectionalLight(color=[1.0, 1.0, 1.0], intensity=3.0)
        scene.add(light, pose=camera_pose)
        
        renderer = pyrender.OffscreenRenderer(viewport_width=384, viewport_height=512)
        color, _ = renderer.render(scene)
        
        # 👇 2D 스크린샷 역시 확실한 절대 경로에 저장합니다!
        save_path = os.path.join(self.output_dir, output_img_name)
        plt.imsave(save_path, color)
        print(f"📸 2D 정면 스크린샷 캡처 완료: {save_path}")
        renderer.delete()

if __name__ == "__main__":
    generator = SMPLAvatarGenerator(model_folder="models")
    
    custom_betas = [1.8421, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    
    # 1. 3D 메쉬 (.obj) 생성
    my_mesh = generator.generate_mesh(custom_betas, "avatar_183cm.obj")
    
    # 2. 2D 스크린샷 (.png) 생성 (클래스 내부 함수로 깔끔하게 호출!)
    generator.render_mesh_to_image(my_mesh, "avatar_183cm_front.png")
    
    print("\n🎉 모든 작업이 끝났습니다! 화면에 찍힌 저장 위치 폴더로 이동해 보세요!")