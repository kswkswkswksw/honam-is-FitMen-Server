# VTON AI 서버 운영 메모

앱과 붙는 GPU 서버. 아바타 생성(SMPL)과 가상 피팅(OOTDiffusion)을 **한 프로세스**에서 처리한다.

## 실행

```powershell
cd C:\Users\USER\fashion_vton_backend
python serve.py
```

- 시스템 Python 3.10(`C:\Users\USER\AppData\Local\Programs\Python\Python310`)을 그대로 쓴다. 별도 가상환경 없음.
- 기동 시 콘솔에 **앱에서 쓸 주소**가 찍힌다. 지금 환경은 `http://172.20.10.10:8000`.
- 기동 직후 OOTD 가중치를 백그라운드로 VRAM에 올린다(30초~1분). 그동안에도 아바타 생성 요청은 받는다.
  로딩 완료 여부는 `GET /api/v1/status` → `{"vton_model_loaded": true}`.
- `reload`와 `workers>1`은 쓰면 안 된다. 모델이 두 번 로딩되어 8GB VRAM이 터진다.

Node 서버(Claude 핏 분석)는 별개로 계속 띄워 둔다.

```powershell
cd C:\Users\USER\fashion_server
node server.js        # :3000
```

## 최초 1회 — 방화벽 열기

휴대폰에서 접속하려면 8000 포트 인바운드를 허용해야 한다. **관리자 권한 PowerShell**에서:

```powershell
New-NetFirewallRule -DisplayName "VTON AI Server 8000" -Direction Inbound `
  -Protocol TCP -LocalPort 8000 -Action Allow -Profile Any
```

Node 서버 포트도 아직 안 열었다면 같이:

```powershell
New-NetFirewallRule -DisplayName "Fashion Node 3000" -Direction Inbound `
  -Protocol TCP -LocalPort 3000 -Action Allow -Profile Any
```

## IP가 바뀌었을 때

와이파이를 옮기면 IP가 달라진다. 확인:

```powershell
(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -eq 'Wi-Fi' }).IPAddress
```

바뀐 주소를 앱 개발자에게 알려주고 앱의 `kAiBaseUrl` 상수를 바꾸게 하면 된다. 서버 코드는 손댈 필요 없다.

## 구조

```
app/
  config.py                  경로 / 기본값(steps, candidates, arm_down 등)
  main.py                    FastAPI 앱, CORS, /static 마운트, 모델 프리로드
  jobs.py                    피팅 작업 상태(메모리)
  api/endpoints.py           REST 엔드포인트
  services/avatar_service.py SMPL 아바타 + GLB 내보내기
  services/vton_service.py   OOTDiffusion 피팅
serve.py                     실행 스크립트
sessions/<session_id>/       세션별 산출물 (그대로 /static 으로 서빙)
    avatar.obj / avatar.glb
    avatar_front.png / avatar_back.png          VTON 입력 인물 이미지
    avatar_front_parse.png / _keypoints.json    마스크용 정답 부위맵
    garments/<job_id>/                          앱이 올린 옷 사진
    results/<job_id>/final_front.png, final_back.png
```

기존 코드를 복제하지 않고 그대로 불러 쓴다:

- 아바타 쪽은 `run_tryon_complete.VirtualTryOnService` — betas 변환식, A-Pose 각도(1.1rad), 부위맵 렌더가 전부 거기 있다. 두 벌로 갈라지면 VTON 마스크가 아바타와 어긋난다.
- 피팅 쪽은 `C:\Users\USER\OOTDiffusion\run\run_fullbody.py`를 **임포트**해서 `wear`, `autocrop_garment`, `load_smpl_pose_parse`, `extend_top_hem`을 호출한다. 서브프로세스가 아니라 임포트라서 모델이 한 번만 로딩된다.

OOTDiffusion 폴더 위치를 옮기면 환경변수 `OOTD_ROOT`로 알려주면 된다.

## 동시성

- open3d 창 생성(아바타 렌더)과 CUDA 추론은 각각 **단일 워커 스레드**로 직렬화한다(`AVATAR_POOL`, `VTON_POOL`).
- 따라서 여러 사용자가 동시에 피팅을 눌러도 순서대로 처리된다. 뒤에 들어온 요청은 `pending` 상태로 대기한다.

## 품질 관련 손잡이

`app/config.py`에서 조정한다. 앱에서 요청마다 덮어쓸 수도 있다.

| 값 | 기본 | 설명 |
|---|---|---|
| `DEFAULT_CANDIDATES` | 2 | 후보를 뽑아 옷 색에서 벗어난 픽셀이 가장 적은 것을 고른다. 시드에 따라 팔/손이 환각으로 생기는 것을 거르는 장치. 늘리면 품질↑ 시간↑ |
| `DEFAULT_STEPS` | 20 | 디퓨전 스텝 |
| `TOP_HEM` | 0.55 | 상의 밑단을 골반의 몇 비율까지 내릴지. 0이면 배꼽티처럼 잘린다 |
| `DEFAULT_ARM_DOWN` | 1.1 | A-Pose 팔 내림 각도(rad). 건드리면 마스크가 무너진다 |

## 정리

`sessions/` 폴더는 계속 쌓인다. 필요하면 통째로 지워도 된다(앱이 다시 아바타를 만들면 된다).
