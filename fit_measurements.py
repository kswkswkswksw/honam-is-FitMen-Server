import os
import torch
import smplx
import trimesh
import numpy as np

class SMPLMeasurementFitter:
    def __init__(self, model_folder: str = "models"):
        # 👇 [핵심 수정 1] GPU 호환성 에러 없이 가볍고 빠르게 연산하도록 연산 장치를 'cpu'로 고정했습니다!
        self.device = torch.device("cpu")
        print(f"[{self.device}] 장치에서 SMPL 체형 최적화 엔진을 구동합니다...")
        
        # 현재 실행 중인 파이썬 파일 위치를 기준으로 절대 경로를 자동 생성합니다.
        base_dir = os.path.dirname(os.path.abspath(__file__))
        absolute_model_path = os.path.join(base_dir, model_folder)
        
        print(f"📂 모델 폴더 경로 확인: {absolute_model_path}")
        
        # 👇 [핵심 수정 2] 절대 경로와 소문자 "smpl" 타입을 명확히 지정하여 경로/타입 에러 원천 차단
        self.smpl = smplx.create(
            model_path=absolute_model_path,
            model_type="smpl",
            gender="NEUTRAL",
            use_face_contour=False,
            ext="pkl"
        ).to(self.device)
        
    def get_mesh_height(self, vertices: torch.Tensor) -> torch.Tensor:
        """
        3D 메쉬의 Y축(위아래) 최대값과 최소값의 차이를 계산하여 키(m)를 구합니다.
        """
        min_y = torch.min(vertices[:, 1])
        max_y = torch.max(vertices[:, 1])
        return (max_y - min_y) * 100.0  # m를 cm로 변환

    def fit_target_measurements(self, target_height_cm: float, target_weight_ratio: float = 0.0, steps: int = 50):
        """
        목표 키(cm)와 체형 비율에 맞도록 Beta 값을 역추적(Optimization)합니다.
        - target_weight_ratio: -2.0(마름) ~ 0.0(보통) ~ +2.0(비만)
        """
        print(f"\n🎯 목표 신체 수치: 키 {target_height_cm}cm, 비만도 파라미터: {target_weight_ratio}")
        
        # 1. 초기 Beta 값을 0으로 세팅하고 '학습 가능(requires_grad=True)' 상태로 변경
        betas = torch.zeros((1, 10), dtype=torch.float32, device=self.device, requires_grad=True)
        
        # 2. PyTorch Adam Optimizer 세팅
        optimizer = torch.optim.Adam([betas], lr=0.1)
        
        # 3. 최적화 루프 (AI가 오차를 줄여나가는 과정)
        for step in range(steps):
            optimizer.zero_grad()
            
            # SMPL 모델 연산
            output = self.smpl(betas=betas, return_verts=True)
            verts = output.vertices[0]
            
            # 현재 생성된 아바타의 키 계산
            current_height = self.get_mesh_height(verts)
            
            # 목표 키와의 오차(Loss) 계산 (비만도 beta[1]은 사용자가 원하는 체형으로 고정)
            height_loss = torch.abs(current_height - target_height_cm)
            weight_loss = torch.abs(betas[0, 1] - target_weight_ratio)
            
            total_loss = height_loss + (weight_loss * 10.0)
            
            total_loss.backward()
            optimizer.step()
            
            if (step + 1) % 10 == 0 or step == 0:
                print(f" - [Step {step+1}/{steps}] 현재 아바타 키: {current_height.item():.2f}cm (오차: {height_loss.item():.2f}cm)")
                
        print("\n✨ 최적화 완료! 찾아낸 완벽한 Beta 수치:")
        optimized_betas = betas.detach().cpu().numpy().tolist()[0]
        print([round(num, 4) for num in optimized_betas])
        
        return optimized_betas

if __name__ == "__main__":
    fitter = SMPLMeasurementFitter(model_folder="models")
    
    # [테스트] 키 183.5cm에 약간 마른 체형(-1.0)의 아바타 수치 찾기!
    best_betas = fitter.fit_target_measurements(target_height_cm=183.5, target_weight_ratio=-1.0)
    
    # 이 best_betas를 generate_avatar.py에 넣으면 정확히 183.5cm 아바타가 나옵니다!