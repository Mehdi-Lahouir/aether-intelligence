FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir --timeout 120 numpy==2.2.6 onnxruntime==1.22.1 tokenizers==0.21.4 fastapi==0.121.3 uvicorn==0.38.0
COPY server.py .
USER 10001
CMD ["uvicorn","server:app","--host","0.0.0.0","--port","8080","--no-access-log"]
