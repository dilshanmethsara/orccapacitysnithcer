# Runs the snatcher as an always-on worker (Railway, Docker, any host).
FROM python:3.11-slim

WORKDIR /app

RUN pip install --no-cache-dir oci

COPY snatch.py start.sh ./
RUN chmod +x start.sh

CMD ["./start.sh"]
