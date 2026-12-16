FROM python:3.12-slim

# Standard library only: nothing is fetched at run time.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    PORT=8080

WORKDIR /srv
COPY app /srv/app
RUN mkdir -p /data && python -m compileall -q /srv/app

EXPOSE 8080
CMD ["python", "-m", "app"]
