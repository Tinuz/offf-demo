FROM python:3.11-slim

WORKDIR /app

COPY workers/unsupervised-classifier-worker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY sdk/python/offf_sdk /app/offf_sdk
COPY workers/unsupervised-classifier-worker /app/worker

ENV PYTHONPATH=/app
ENTRYPOINT ["python", "/app/worker/worker.py"]
