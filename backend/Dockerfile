FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip,sharing=locked pip install --timeout 180 -r requirements.txt
COPY . .
USER 10001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM runtime AS research
USER root
RUN --mount=type=cache,target=/root/.cache/pip,sharing=locked pip install --timeout 180 langgraph==1.0.10
USER 10001
CMD ["python", "research_worker.py"]

FROM research AS tests
USER root
RUN --mount=type=cache,target=/root/.cache/pip,sharing=locked pip install --timeout 180 pytest==8.4.2 httpx==0.28.1
USER 10001
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
