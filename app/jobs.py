"""가상 피팅 작업 상태 저장소.

피팅은 GPU 에서 수십 초~수 분 걸리므로 HTTP 요청을 붙잡고 있지 않는다.
POST 는 job_id 만 돌려주고 앱이 GET 으로 폴링한다. 서버가 단일 프로세스
(workers=1) 라 메모리 딕셔너리로 충분하다. 재시작하면 진행 중이던 작업은
사라지지만 결과 이미지는 세션 폴더에 남는다.
"""

import threading
import time
import uuid

PENDING = "pending"
RUNNING = "running"
DONE = "done"
ERROR = "error"

# 오래된 작업은 이 시간이 지나면 조회 시 정리한다 (2시간)
_TTL_SEC = 2 * 60 * 60


class JobStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._jobs = {}

    def create(self, session_id):
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id,
                "session_id": session_id,
                "status": PENDING,
                "message": "대기 중",
                "progress": 0.0,
                "result": {},
                "error": None,
                "created_at": time.time(),
            }
        return job_id

    def update(self, job_id, **fields):
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job.update(fields)

    def get(self, job_id):
        with self._lock:
            self._sweep()
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def _sweep(self):
        """락을 잡은 상태에서만 호출한다."""
        now = time.time()
        stale = [k for k, v in self._jobs.items()
                 if v["status"] in (DONE, ERROR) and now - v["created_at"] > _TTL_SEC]
        for k in stale:
            del self._jobs[k]


job_store = JobStore()
