# Running Dessq Locally & Deploying on Render

## 1. Run the Full Stack with Docker Compose (Recommended)

Docker builds and runs PostgreSQL (`pgvector`), the read-only MCP server, the FastAPI backend (with live Deepgram Nova-3 WebSocket STT), and the production Nginx frontend (HTTP + WebSocket `/api` proxy).

If port `8000` is already occupied locally, override `API_PORT` and `MCP_SERVER_PORT` in your shell without modifying `.env`:

```powershell
$env:API_PORT = "8010"
$env:MCP_SERVER_PORT = "8011"
$env:FRONTEND_PORT = "5173"
docker compose up -d --build
```

Verify health:
- Frontend UI: `http://localhost:5173/`
- Backend API: `http://localhost:8010/api/v1/health`
- MCP Postgres server: `http://localhost:8011/health`

If ports `8000`, `8001`, and `5173` are free, plain `docker compose up -d --build` runs the defaults.

To stop the app containers while keeping Postgres data:
```powershell
docker compose stop frontend backend mcp-postgres
```

*First-boot note:* `dessq-backend` downloads `~647 MB` of ONNX models into the persistent `hf_cache` Docker volume on first start (subsequent restarts load from cache in seconds).

### Optional: Frontend Dev Server (HMR)
With `dessq-backend` running on `http://127.0.0.1:8010`:

```powershell
cd frontend
npm install
npm run dev
```

Vite proxies both HTTP and WebSocket `/api/*` requests to `http://127.0.0.1:8010` (override with `VITE_DEV_PROXY_TARGET`).

### Why native Windows `uv sync` fails
`fast-gliner==0.4.1` only publishes prebuilt wheels for Linux and macOS, not `win_amd64`, so native Windows `uv sync` falls back to compiling the Rust sdist (`ort-sys = "=2.0.0-rc.9"`), which requires MSVC C++ Build Tools. Running via Docker uses the Linux wheel cleanly with no changes to `pyproject.toml` or `uv.lock`.

---

## 2. Deploy on Render (`render.yaml`)

1. Push the repository to GitHub/GitLab (never commit `.env`).
2. In the Render Dashboard, choose **New -> Blueprint** and select this repository. Render reads [`render.yaml`](render.yaml) and provisions:
   - `dessq-postgres` (managed PostgreSQL 16, `basic-256mb`, region `oregon`)
   - `dessq-mcp-postgres` (Private Service, Docker, `starter`, `PORT=8001`, TCP health check)
   - `dessq-backend` (Web Service, Docker, `standard` / 2 GB RAM, HTTP health check `/api/v1/health`, WebSocket live STT at `/api/v1/voice/stt/stream`)
   - `dessq-frontend` (Static Site, `rootDir: frontend`, `npm ci && npm run build`, publishes `dist/`)
3. Fill every `sync: false` environment variable in Render:
   - **`dessq-backend`:** `GEMINI_API_KEY` (or `NACE_API_KEY` if you switch `DECISION_PROVIDER=drex`), `SARVAM_API_KEY`, `DEEPGRAM_API_KEY`, `CORS_ORIGINS` (`https://dessq-frontend.onrender.com`, comma-separated if multiple, no trailing slash). Optional: `MONDAY_API_KEY`, `MONDAY_BOARD_ID`, `LANGSMITH_API_KEY` (with `LANGSMITH_TRACING=true`).
   - **`dessq-frontend`:** `VITE_API_BASE_URL` (the public URL of `dessq-backend`, e.g. `https://dessq-backend.onrender.com`, no trailing slash). Live voice transcription derives `wss://<backend>/api/v1/voice/stt/stream` automatically.
   - **`dessq-mcp-postgres`:** `MCP_DATABASE_URL` — set this **after** step 4 using the `dessq_mcp_ro` role credentials (never reuse the read-write `dessq_app` URL for MCP).
4. **Initialize Postgres schema, seed data, and `dessq_mcp_ro` role:**
   Open a Shell on `dessq-backend` (which already has `DATABASE_URL` injected and `db/init/` + `scripts/init_db.py` baked into the image) and run:
   ```bash
   MCP_DB_PASSWORD='<strong-random-password>' python scripts/init_db.py
   ```
   Then construct the internal `dessq_mcp_ro` URL by replacing the username and password in `dessq-postgres`'s internal connection string with `dessq_mcp_ro:<same-password>`, save it as `MCP_DATABASE_URL` on `dessq-mcp-postgres`, and redeploy `dessq-mcp-postgres`.

   `scripts/init_db.py` is idempotent:
   - Strips the hardcoded dev role block from `db/init/001_schema_and_roles.sql`.
   - Runs `CREATE EXTENSION IF NOT EXISTS vector`, creates `hr_it`, `rag`, and `observability` schemas/tables/indexes, and applies `db/init/002_seed_hr_it.sql` (`ON CONFLICT DO NOTHING`).
   - Creates/updates `dessq_mcp_ro` with `default_transaction_read_only = on`, `statement_timeout = '5000ms'`, `search_path = hr_it`, and strict `SELECT`-only access to `hr_it`.
   - If your managed DB user lacks `CREATEROLE`, create `dessq_mcp_ro` manually with your provider's admin role and re-run with `--skip-role`.
   - On first boot after schema initialization, `dessq-backend` automatically ingests `data/policies/*.md` into `rag.policy_chunks` if the table is empty.

---

## 3. Render Sizing & Operational Caveats

- **RAM for ONNX models:** Startup warms both `gravitee-io/Llama-Prompt-Guard-2-22M-onnx` (`~78 MB`) and `onnx-community/gliner_multi_pii-v1` (`onnx/model_fp16.onnx`, `~553 MB` + `~16 MB` tokenizer). Measured steady-state RSS inside Docker is **`~1.23 GiB`** for `dessq-backend` (vs **`~93 MiB`** for `dessq-mcp-postgres`). Keep `dessq-backend` on at least **`standard` (2 GB RAM)** — `starter` (512 MB) will OOM.
- **Ephemeral filesystem:** Without a Render Disk, `/app/data/voice_recordings`, `/app/logs`, and `/app/.cache/huggingface` are wiped on every deploy/restart. Attach a Render Disk only if you also handle directory ownership for non-root UID `1000` (`dessq`) at container startup, or move voice archiving to S3/R2.
- **Private service health checks:** Render `pserv` services only support TCP probes, not `healthCheckPath`. `dessq-mcp-postgres` still exposes `GET /health` for internal checks.
- **WebSockets on Render:** Render Web Services support WSS natively on `https://` services with zero extra routing config.
- **CORS & Origin checks:** `dessq-backend` validates both HTTP CORS and WebSocket `Origin` headers against `CORS_ORIGINS` (plus same-host and localhost loopback). Set `CORS_ORIGINS` to your exact deployed frontend origin(s).
