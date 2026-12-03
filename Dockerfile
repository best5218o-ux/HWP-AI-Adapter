# HWP AI 어댑터 — MCP 서버(표준입출력) 컨테이너
# 빌드:  docker build -t hwpai .
# 실행:  docker run -i --rm -v "$PWD:/data" hwpai   (문서는 /data/〈폴더〉, 변환본은 그 옆 /data/〈폴더〉_hwpx변환)
FROM python:3.12-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends nodejs \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir olefile cryptography
WORKDIR /app
COPY app /app/app
ENV PYTHONPATH=/app/app PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /data
CMD ["python", "-m", "hwpai", "mcp"]
