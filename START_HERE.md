# PipeMind — Start Here

## 1. Option A — Docker (Recommended)

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
```

**macOS / Linux**

```bash
cp .env.example .env
```

Edit `.env` and set your LLM provider key, model IDs, `E2B_API_KEY`, and `E2B_TEMPLATE_ID`. Do not share or commit `.env`.

Then start the container and run an experiment:

```bash
docker compose up --build -d
docker compose exec pipemind python check_sandbox.py
docker compose exec -it pipemind python run_graph.py examples/sample_churn.csv "Predict customer churn"
```

## 2. Option B — Local Python (3.11+)

From the project folder:

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

## 2. Check your E2B template

The template must contain the exact package versions listed in
`sandbox/requirements.sandbox.txt`. Those versions are pinned in the host's
`requirements.txt` as well, so a sandbox-trained model can be loaded locally.

```bash
python check_sandbox.py
```

Fix any reported version mismatch before a real experiment. The graph also runs this preflight
by default; `SANDBOX_PREFLIGHT=0` disables the preflight only (it does not fix incompatibilities).

## 3. Run PipeMind

```bash
python run_graph.py examples/sample_churn.csv "Predict customer churn"
```

Follow the terminal prompts for objective/target approval, clarifications, optional optimization
approval, and final report approval. To resume a paused or retryable run, use the same `--thread`
identifier shown by the CLI.

## 4. Start monitoring

Keep PipeMind running in its Python process. In another terminal, from the project root:

```bash
# Copy and edit the Grafana password first.
cp monitoring/.env.example monitoring/.env
docker compose --env-file monitoring/.env -f monitoring/docker-compose.yml up -d
```

On Windows, use `Copy-Item monitoring/.env.example monitoring/.env` instead of `cp`.

- Grafana: http://localhost:3000
- Prometheus: http://localhost:9090
- PipeMind metrics: http://localhost:8000/metrics

The preconfigured Grafana dashboard is in the **PipeMind** folder. Monitoring is optional;
PipeMind continues if Prometheus/Grafana are stopped or the metrics endpoint cannot start.


