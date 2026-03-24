FROM python:3.12-slim

WORKDIR /app

COPY tools/seed/requirements.txt /app/tools/seed/requirements.txt
RUN pip install --no-cache-dir -r /app/tools/seed/requirements.txt

COPY tools/seed /app/tools/seed

ENTRYPOINT ["python", "/app/tools/seed/seed.py"]
