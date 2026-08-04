  import os
import json

class VTONDataParser:
    def __init__(self, json_path: str = "winfo_train.json"):
        self.json_path = json_path
        self.data = self._load_json()
        
    def _load_json(self):
        if not os.path.exists(self.json_path):
            print(f"⚠️ 경고: [{self.json_path}] 파일을 찾을 수 없습니다.")
            return []
        with open(self.json_path, "r", encoding="utf-8") as f:
            return json.load(f)
            
    def get_outfit_info(self, wearing_filename: str):
        """
        특정 전신 사진(wearing) 파일명에 매칭되는 상의/하의/모자 ID 정보를 조회합니다.
        """
        for item in self.data:
            if item.get("wearing") == wearing_filename:
                return {
                    "hat": item.get("hat"),
                    "main_top": item.get("main_top"),
                    "inner_top": item.get("inner_top"),
                    "bottom": item.get("bottom"),
                    "shoes": item.get("shoes")
                }
        return None

if __name__ == "__main__":
    # [테스트] winfo_train.json에서 첫 번째 데이터 조회하기
    parser = VTONDataParser("winfo_train.json")
    sample_wearing = "1008_A001_000.jpg"
    outfit = parser.get_outfit_info(sample_wearing)
    
    print(f"🎯 조회 대상 전신 사진: {sample_wearing}")
    print(f"🧥 매칭된 의류 데이터(JSON): {outfit}")
    # 출력 예시: {'hat': '1008013', 'main_top': '1008011', 'inner_top': None, 'bottom': '1008012', 'shoes': None}[cite: 5]