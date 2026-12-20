FROM python:3.12-slim-bookworm
WORKDIR /srv/xvr
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* && useradd -u 10001 -m xvr
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py models.py smoke_pilot.py ./
COPY engine/ engine/
COPY static/ static/
COPY templates/ templates/
RUN mkdir -p instance static/uploads storage/videos temp && chown -R xvr:xvr instance static/uploads storage temp
USER xvr
RUN python smoke_pilot.py
CMD ["gunicorn","--bind=0.0.0.0:8000","--workers=1","--threads=24","--timeout=120","app:app"]
