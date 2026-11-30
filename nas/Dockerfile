FROM python:3.13-slim
RUN pip install --no-cache-dir "aiohttp>=3.9,<4"
WORKDIR /app
COPY media_store.py /app/
ENV PYTHONUNBUFFERED=1
USER 1000:10
CMD ["python", "media_store.py"]
