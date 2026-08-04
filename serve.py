"""VTON AI 서버 실행 스크립트.

    cd C:\\Users\\USER\\fashion_vton_backend
    python serve.py

같은 와이파이의 휴대폰에서 http://<이 PC의 IP>:8000 으로 접속한다.
GPU 를 쓰는 단일 프로세스여야 하므로 workers=1, reload 는 끈다
(reload 를 켜면 모델이 두 번 로딩되어 VRAM 이 터진다).
"""

import socket

import uvicorn

from app.config import HOST, PORT


def lan_ip():
    """휴대폰이 접속할 이 PC 의 로컬 IP 를 알아낸다."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    print("=" * 60)
    print(" 앱에서 쓸 주소: http://{}:{}".format(lan_ip(), PORT))
    print(" API 문서:       http://{}:{}/docs".format(lan_ip(), PORT))
    print("=" * 60)
    uvicorn.run("app.main:app", host=HOST, port=PORT, workers=1, reload=False)
