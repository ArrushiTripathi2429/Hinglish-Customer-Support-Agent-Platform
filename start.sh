#!/usr/bin/env bash
# Starts the API (private, port 8000) and the Streamlit UI (public) together.
set -e
python -m data.seed_orders
uvicorn app.main:app --host 127.0.0.1 --port 8000 &
exec python -m streamlit run frontend.py \
  --server.address 0.0.0.0 --server.port "${PORT:-7860}" --server.headless true
