import os
import fal_client
from PIL import Image
import requests

def run_idm_vton_api(avatar_img_path: str, garment_img_path: str, api_key: str):
    """
    Fal.ai의 IDM-VTON API를 호출하여 가상 피팅을 수행하고 결과 이미지를 다운로드합니다.
    """
    # 1. 환경 변수에 API Key 설정 (fal_client가 자동으로 인식합니다)
    os.environ["FAL_KEY"] = api_key
    
    print("🚀 Fal.ai 클라우드 서버로 가상 피팅 요청을 전송합니다...")
    
    # 2. 로컬에 있는 이미지를 Fal 클라우드에 업로드하고 임시 URL 획득
    avatar_url = fal_client.upload_file(avatar_img_path)
    garment_url = fal_client.upload_file(garment_img_path)
    
    print(f"📤 아바타 이미지 업로드 완료: {avatar_url}")
    print(f"📤 의류 이미지 업로드 완료: {garment_url}")
    
    # 3. IDM-VTON 모델에 전달할 파라미터 설정
    arguments = {
        "human_image_url": avatar_url,
        "garment_image_url": garment_url,
        "description": "Virtual try-on using high quality diffusion model",
        "category": "upper-body",  # 상의인 경우 upper-body, 전신인 경우 지정
        "garment_des": "Detailed garment item"
    }
    
    # 4. Fal.ai 엔드포인트 호출 (IDM-VTON)
    # 대기(Queued) 상태부터 실시간으로 로그를 받아오며 연산을 수행합니다.
    handler = fal_client.submit(
        "fal-ai/idm-vton",
        arguments=arguments,
    )
    
    print("⏳ AI가 의류를 아바타에 맞게 정밀 합성하는 중입니다 (약 3~5초 소요)...")
    result = handler.get()
    
    # 5. 결과 이미지 URL 확인 및 다운로드
    output_image_url = result.get("image", {}).get("url")
    print(f"✨ 가상 피팅 성공! 결과 이미지 URL: {output_image_url}")
    
    # 결과 이미지 다운로드 및 저장
    if output_image_url:
        response = requests.get(output_image_url)
        output_path = "output/final_tryon_result.png"
        os.makedirs("os.path.dirname(output_path)", exist_ok=True)
        
        with open(output_path, "wb") as f:
            f.write(response.content)
        print(f"💾 최종 피팅 결과물 저장 완료: {output_path}")
        return output_path
        
    return None

if __name__ == "__main__":
    # [테스트 실행]
    # 발급받은 본인의 Fal.ai API 키를 입력하세요!
    FAL_API_KEY = "YOUR_FAL_API_KEY_HERE" 
    
    # 테스트용 아바타 이미지와 배경이 제거된 옷 사진 경로
    my_avatar = "output/custom_user_avatar.png" # 또는 준비된 2D 전신 사진
    my_garment = "output/clean_shirt.png"       # 배경 제거된 바닥샷 옷 사진
    
    # API 실행
    # run_idm_vton_api(my_avatar, my_garment, FAL_API_KEY)