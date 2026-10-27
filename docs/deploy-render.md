# Deploying TMU CAT Studio on Render (`onrender.com`)

TMU CAT Studio includes turnkey Docker and Render Blueprint configurations (`Dockerfile`, `render.yaml`, `scripts/render_start.sh`) so both the **FastAPI OOXML/CAT backend** (`/api/v1/*`) and the **compiled React 18 CAT Studio frontend** (`/`) run together as a **single unified Render Web Service** on one HTTPS domain (`https://<your-service>.onrender.com`).

---

## Important Architecture Note Before Deploying (Persistent Disks)

TMU CAT Studio guarantees **byte-for-byte OOXML round-trip fidelity** by storing every uploaded `.docx` package in an immutable SHA-256-verified artifact directory (`TMU_CAT_STORAGE_ROOT`) and copying untouched ZIP parts directly during export.

- **Recommended (Persistent Production — Render `Starter` Plan, ~$7/mo):** Attach a **Render Persistent Disk** mounted at `/var/data`. Both your database and uploaded `.docx` files survive restarts and redeployments.
- **Evaluation Only (Render `Free` Plan — Ephemeral Disk):** Render's Free tier does not allow Persistent Disks and spins down after 15 minutes of inactivity. Everything works during an active session, **but container restarts or redeploys wipe local disk files** (meaning `.docx` files uploaded before a container sleep/redeploy cannot be exported afterward unless backed up).

---

## Option 1 — 1-Click Render Blueprint Deploy (Recommended)

This repository includes `render.yaml` at the root.

1. Merge/push this branch to GitHub (`translationsanp-netizen/Vertias_CAT_New`).
2. Sign in to [https://dashboard.render.com](https://dashboard.render.com).
3. Click **New +** → **Blueprint**.
4. Connect your GitHub repository (`Vertias_CAT_New`) and select the branch (`main` after merging).
5. Render will detect `render.yaml` and pre-configure:
   - **Service:** `tmu-cat-studio` (`runtime: docker`, `./Dockerfile`)
   - **Health Check:** `/api/v1/health`
   - **Persistent Disk:** `tmu-cat-data` mounted at `/var/data` (`5 GB`)
   - **Environment Variables:**
     - `TMU_CAT_ENVIRONMENT=production`
     - `TMU_CAT_DATABASE_URL=sqlite:////var/data/tmu_cat.db` *(4 slashes for absolute `/var/data/...` path)*
     - `TMU_CAT_STORAGE_ROOT=/var/data/artifacts`
6. Click **Apply**. Once the build finishes (~2–3 minutes), open `https://<your-service>.onrender.com`.

---

## Option 2 — Manual Render Web Service Setup (With or Without Render PostgreSQL)

If you prefer configuring the service manually in the Render UI (or testing on the **Free** tier):

1. In Render Dashboard, click **New +** → **Web Service** → connect `Vertias_CAT_New`.
2. Configure basic settings:
   - **Language / Runtime:** `Docker`
   - **Dockerfile Path:** `./Dockerfile`
   - **Instance Type:** `Starter` *(for Persistent Disk)* or `Free` *(ephemeral demo only)*
3. Under **Advanced** → **Health Check Path**, set:
   ```text
   /api/v1/health
   ```
4. **If using `Starter` (Persistent Disk):**
   - Go to **Disks** → **Add Disk**:
     - **Name:** `tmu-cat-data`
     - **Mount Path:** `/var/data`
     - **Size:** `5 GB` (or larger)
   - Set **Environment Variables**:
     - `TMU_CAT_ENVIRONMENT` = `production`
     - `TMU_CAT_STORAGE_ROOT` = `/var/data/artifacts`
     - `TMU_CAT_DATABASE_URL` = `sqlite:////var/data/tmu_cat.db`
       *(Or, if you also created a **Render PostgreSQL** instance for multi-user concurrency, paste its **Internal Database URL** `postgres://...` into `TMU_CAT_DATABASE_URL` — `psycopg` v3 is pre-installed and `postgres://` is automatically normalized to `postgresql+psycopg://` + `pg_trgm`.)*
5. **If testing on `Free` (No Disk):**
   - No environment variables are strictly required (defaults to `/app/data/runtime`), or set `TMU_CAT_DATABASE_URL` to a Free Render PostgreSQL **Internal Database URL** (note: uploaded `.docx` binaries in `/app/data/runtime/artifacts` will still be ephemeral on Free tier).
6. Click **Create Web Service**.

---

## Option 3 — Split Deployment (Render Static Site + Render Python Web Service)

If you ever want to host the React UI on Render's **Static Site** CDN separately from the Python API:

1. **Backend Web Service (Docker or Python 3.11):**
   - Deploy using `./Dockerfile` (or Root Directory `backend`, Build Command `pip install .`, Start Command `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
   - Copy its public URL, e.g. `https://tmu-cat-api.onrender.com`.
2. **Frontend Static Site:**
   - **Root Directory:** `frontend`
   - **Build Command:** `npm ci && npm run build`
   - **Publish Directory:** `dist`
   - **Environment Variable:** `VITE_API_BASE_URL=https://tmu-cat-api.onrender.com`
