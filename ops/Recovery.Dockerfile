FROM pgvector/pgvector:pg16
COPY --from=runtime /usr/local/ /usr/local/
RUN ldconfig && python -c "import psycopg,minio,hashlib"
COPY recovery.py /recovery.py
ENTRYPOINT ["python","-u","/recovery.py"]
