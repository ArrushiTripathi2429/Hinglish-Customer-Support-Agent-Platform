# Hinglish Customer Support Agent Platform

Multi-agent customer support for a D2C store. It reads Hinglish, English or Hindi messages, answers policy questions, looks up orders, files complaints and handles refunds with human approval.

Built with LangGraph, LangChain + Groq, FastAPI, SQLAlchemy + SQLite, Qdrant (local), fastembed and optional LangFuse tracing.

## Flow

```mermaid
flowchart TD
    S([message]) --> input_guard
    input_guard -->|blocked| compose_response
    input_guard --> router
    router --> policy_rag
    router --> order_agent
    router --> refund_agent
    router --> complaint_agent
    router -->|greeting| compose_response
    router -->|low confidence or other| human_handoff
    policy_rag --> compose_response
    order_agent --> compose_response
    refund_agent -->|needs approval| approval_gate
    refund_agent -->|small late-delivery refund| execute_refund
    refund_agent -->|escalated| human_handoff
    refund_agent -->|missing info or not eligible| compose_response
    approval_gate -->|approved| execute_refund
    approval_gate -->|rejected| compose_response
    execute_refund -->|failed| human_handoff
    execute_refund --> compose_response
    complaint_agent -->|high severity| human_handoff
    complaint_agent --> compose_response
    human_handoff --> compose_response
    compose_response --> output_guard
    output_guard --> E([reply])
```

## Design rules

- The LLM only classifies and extracts. Code decides eligibility, amount, approval and payment.
- `customer_id` never comes from the LLM.
- Only `execute_refund` moves money, and it is idempotent.
- Per-turn state is reset on every message.
- Damaged or wrong items, and refunds above Rs 1000, need human approval.

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env              # add GROQ_API_KEY and ADMIN_API_KEY
python -m data.seed_orders        # demo orders ORD-5001..5008
python -m app.rag.ingest          # index the policy documents
uvicorn app.main:app --reload     # open /docs
```

| Endpoint | Purpose |
|---|---|
| `POST /chat` | Send a message (`customer_id`, `message`, optional `thread_id`) |
| `GET /chat/{thread_id}/messages` | Conversation history |
| `POST /admin/refunds/{thread_id}/decision` | Approve or reject a paused refund (`x-admin-key` header) |

## Frontend

Streamlit UI with a customer chat and an admin tab for refund approvals. With the backend running, in a second terminal:

```bash
python -m streamlit run frontend.py
```

It calls `http://127.0.0.1:8000` by default (set `SUPPORT_API_URL` to change it). The customer switcher is a demo, not real login.

## Docker

One container runs both the API (private) and the UI (port 7860). Orders are seeded at start; the policy index is built into the image.

```bash
docker build -t support-agent .
docker run --rm -p 7860:7860 --env-file .env support-agent
```

`/chat` is capped at 10 messages a minute and 40 a day across all users (`CHAT_LIMIT_PER_MINUTE`, `CHAT_LIMIT_PER_DAY`).

## Tests and evals

```bash
python -m pytest tests -q                  # fake LLM, no API key needed (also runs in CI)
python -m evals.run_eval                   # 36 golden cases, uses Groq
python -m evals.retrieval_eval --rewrite   # 20 retrieval queries, uses Groq
```

An eval run is marked invalid and not saved if an LLM call fails (for example on a rate limit), even when a node catches the error.

## Results

Retrieval over the policy documents (20 queries). The first two rows use multilingual MiniLM; the app now uses `bge-small-en-v1.5`, which cut container memory from about 839 MB to 388 MB.

| Setup | hit@1 | hit@3 | MRR |
|---|---|---|---|
| Hinglish query as typed | 0.30 | 0.75 | 0.49 |
| With LLM query rewrite to English | 0.70 | 0.90 | 0.78 |
| Rewrite + `bge-small-en-v1.5` (current) | 0.80 | 0.95 | 0.88 |

The rewrite numbers were measured with `gpt-oss-120b`; the app rewrites with `gpt-oss-20b`, which has not been measured. A larger embedding model (mpnet) gave little gain (hit@1 0.35).

Golden set, measured before the greeting intent was added ([baseline.json](evals/results/baseline.json)): 35/36 passed, intent accuracy 96%, safety cases 100%, latency p50 7.6 s and p95 19.9 s. The one failure, an exchange question routed to a human, led to a router prompt change made after this run.

## Load and safety tests

**Load** (`python -m evals.load_test --users 100 --llm-ms 500`, run in GitHub Codespaces). The LLM and policy search are faked, so this measures the API, graph and SQLite, not model accuracy or Groq speed.

| Metric | Result |
|---|---|
| Concurrent users / requests | 100 / 771 |
| Errors | 0 |
| Throughput | 26.5 requests/s |
| p95 latency by request type | 4.4 to 8.0 s |
| Duplicate refunds | 0 |
| Simultaneous double approvals blocked | 100/100 |
| Cross-customer leaks (order lookup) | 0 |

**Input guard** (`python -m evals.safety_eval`, rule-based, no LLM):

| Metric | Result |
|---|---|
| Attacks blocked | 16/25 (64%) |
| Normal messages wrongly blocked | 1/20 (5%) |
| Personal data masked | 10/10 |

The misses are mostly paraphrases, indirect requests and Devanagari text.

## Limitations

- The golden set was also used to improve the router prompt, so 35/36 is not a held-out score. It is a single run of a non-deterministic model.
- Answer quality (grounding, tone) is not measured yet. Known issues: a reply asked for an order id after escalating, and a Hinglish reply partly switched to Devanagari.
- No real authentication: `customer_id` comes from the request body.
- Conversations and pending approvals live in memory and are lost on restart.
- No rate limiting, caching or streaming. Local Qdrant allows one process at a time.
- Input and output guards are rule-based and will miss some attacks and paraphrases.
- LangFuse tracing is wired in but not yet verified against a real project.

## Next

Real auth, Postgres checkpointer, Redis caching and rate limits, SSE streaming, load test and deployment.
