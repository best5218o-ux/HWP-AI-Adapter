"""hwpai — HWP·HWPX 를 AI 가 읽을 수 있는 형태(마크다운·표 CSV·RAG 청크)로."""
from .api import read, convert  # noqa: F401

__version__ = "0.9.5"          # 2026-12-03 전달판 5차(0.9.4 + 폴더 자동 변환 상시 켜 두기·한글 97 HML 그림)
__build__ = "2026-12-03"
