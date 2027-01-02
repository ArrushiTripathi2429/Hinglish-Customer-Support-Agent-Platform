FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 EMBEDDING_CACHE=/app/model_cache QDRANT_PATH=/app/qdrant_data
RUN useradd -m -u 1000 app
WORKDIR /app
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt
RUN chown app /app
COPY --chown=app . .
USER app
# downloads the embedding model and builds the policy index into the image
RUN python -m app.rag.ingest
EXPOSE 7860
CMD ["bash", "start.sh"]
