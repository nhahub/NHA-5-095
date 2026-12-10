# PipeMind

### Intelligent Multi-Agent AutoML & Data Intelligence Platform

PipeMind is a platform for managing machine-learning experiments through a coordinated AI workflow. It brings together dataset profiling, task assessment, experiment planning, model execution, result evaluation, optional optimization, and final artifact export.

The project combines a **Flutter application**, an **ASP.NET Core 10 backend**, and a **Python-based multi-agent AI engine** orchestrated with **LangGraph**.

---

## Project at a Glance

- **Profile data:** inspect datasets and prepare them for machine-learning tasks.
- **Assess the task:** identify the ML problem, target variable, and relevant columns.
- **Plan experiments:** define candidate models, preprocessing, data splitting, and evaluation metrics.
- **Execute experiments:** run generated training workflows in an isolated E2B sandbox.
- **Review results:** use deterministic validation and the Critic Agent to assess plans and outcomes.
- **Revise when needed:** allow bounded revisions within configured workflow limits.
- **Optimize optionally:** generate and assess bounded optimization candidates against the baseline.
- **Evaluate and export:** perform final held-out evaluation, request user approval, and export the selected model artifacts and reports.

## System Architecture

PipeMind is organized into three main application layers:

| Layer | Technology | Main responsibility |
|---|---|---|
| Main user interface | Flutter | User-facing application for datasets, experiments, and results |
| Backend | ASP.NET Core 10 | REST API, authentication, application services, and persistence integration |
| AI and AutoML engine | Python | Data processing, agent execution, model training, evaluation, and reporting |

The Python engine uses **LangGraph** to coordinate workflow state and transitions, and **LangChain** for LLM integration. The system also uses supporting services for storage, isolated execution, monitoring, and observability.

### Architecture Diagram

```mermaid
flowchart TD
    U[User] --> FE[Flutter Frontend]
    FE <--> API[ASP.NET Core 10 Backend]
    API <--> AI[Python AI / AutoML Service]

    subgraph WF[LangGraph Multi-Agent Workflow]
        A[Assessment Agent] --> P[Planning Agent]
        P --> E[Execution Agent]
        E --> C[Critic Agent]
        C -->|Revise within limits| P
        C -->|Accept| O[Optional Optimization]
        O --> F[Final Evaluation and Approval]
        C --> F
    end

    AI --> WF
    E <--> S[E2B Isolated Execution]
    AI <--> L[LLM Providers]
    API <--> DB[(PostgreSQL)]
    AI <--> CK[(SQLite Checkpoints)]
    API <--> OBJ[(Amazon S3 / S3-Compatible Storage)]
    AI --> R[Reports and Model Artifacts]
    AI --> MON[Prometheus / Grafana]
    AI -. Optional tracing .-> LF[Langfuse]
```

### Multi-Agent Components

| Agent / Component | Responsibility |
|---|---|
| Orchestrator | Coordinates the workflow, shared state, conditional routing, approvals, and bounded revisions. |
| Assessment Agent | Analyzes the dataset and assesses the requested ML task. |
| Planning Agent | Creates experiment plans and configuration choices. |
| Execution Agent | Prepares and runs model-training workflows. |
| Critic Agent | Reviews execution plans and results using validation checks and LLM-based assessment. |
| Optimization Planner | Proposes bounded optimization configurations. |
| Optimization Assessor | Evaluates optimization candidates against the baseline. |
| Reporting Agent | Produces the final experiment report after approval. |

## Workflow

1. **Dataset preparation:** load, validate, clean, and profile the dataset.
2. **Task assessment:** identify the ML task and target, then confirm the configuration with the user.
3. **Experiment planning:** generate and validate the experiment design.
4. **Execution:** train candidate models in the isolated E2B environment.
5. **Critic review:** validate the plan and results; request a limited revision when necessary.
6. **Optional optimization:** generate and compare bounded candidates against the baseline.
7. **Final evaluation:** evaluate the selected model on held-out test data.
8. **Approval and outputs:** obtain final user approval, generate reports, and export model artifacts.

## Technology Stack

| Area | Technologies |
|---|---|
| Frontend | Flutter |
| Backend | ASP.NET Core 10, REST API, Identity / JWT |
| AI Engine | Python |
| Agent Workflow | LangGraph, LangChain |
| Data Processing | Pandas, NumPy |
| Machine Learning | Scikit-learn |
| Isolated Execution | E2B Code Interpreter |
| Application Database | PostgreSQL |
| Workflow Checkpoints | SQLite |
| Artifact and Object Storage | Amazon S3 / S3-compatible storage |
| Monitoring | Prometheus, Grafana |
| LLM Observability | Langfuse (optional) |
| Reporting | Markdown, PDF / ReportLab |
| Containerization | Docker, Docker Compose |

## Repository Structure

```text
PipeMind/
├── agents/                 # Specialized AI agents
├── core/                   # Workflow graph, state, contracts, and orchestration
├── services/               # Python API and supporting services
├── backend/                # ASP.NET Core backend
├── apps/web/Frontend/      # Flutter application
├── sandbox/                # E2B sandbox configuration and helpers
├── catalogs/               # Model, metric, preprocessing, and optimization catalogs
├── examples/               # Sample datasets
├── tests/                  # Automated tests
├── monitoring/             # Prometheus and Grafana configuration
├── outputs/                # Generated reports and model artifacts
├── run_graph.py            # Python workflow entry point
├── requirements.txt        # Python dependencies
├── Dockerfile              # Python AI service image
└── docker-compose.yml      # Multi-service deployment configuration
```

A separate **Streamlit demonstration interface** may be included alongside the main Flutter application for simplified project walkthroughs. It is an alternative demo UI, not a replacement for the Flutter frontend or a claim of full feature parity.

## Getting Started

### Requirements

- Python 3.11 or later
- Docker Engine / Docker Desktop with Docker Compose v2 for containerized deployment
- Flutter SDK for frontend development
- .NET 10 SDK for backend development
- An LLM provider API key (for example, OpenRouter or Groq)
- E2B API credentials and a compatible sandbox template for isolated model execution
- PostgreSQL and S3-compatible storage for the configured full-stack deployment

### Run the Python Workflow Locally

From the repository root:

```bash
python -m venv .venv
```

Activate the environment and install dependencies:

```bash
# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirements.txt
```

Configure the required environment variables and credentials for the LLM provider and E2B. Then validate the configuration and run a sample workflow:

```bash
python run_graph.py --validate-config
python check_sandbox.py
python run_graph.py examples/sample_churn.csv "Predict customer churn"
```

### Run the Full Docker Compose Stack

The root `docker-compose.yml` describes the multi-service deployment, including the Python AI service, ASP.NET Core API, Flutter web frontend, and Nginx reverse proxy. The supplied production configuration expects **external PostgreSQL (Amazon RDS) and private S3 storage**; it does not provision local PostgreSQL or MinIO services.

Create a `.env` file in the repository root and configure the variables required by `docker-compose.yml`, including database connection details, S3 bucket and region, JWT signing key, internal AI service key, LLM credentials, and E2B credentials. Do not commit real secrets.

Start the stack:

```bash
docker compose up --build -d
```

Check service status and logs:

```bash
docker compose ps
docker compose logs -f
```

Stop the stack:

```bash
docker compose down
```

The exact public URL and enabled endpoints depend on the deployment environment and its Nginx, DNS, and TLS configuration.

## Model Artifacts and Reports

After final evaluation and user approval, PipeMind exports the selected fitted model and related experiment outputs. Depending on the run configuration, these may include:

- **Fitted model pipeline** (`model.pkl`)
- **Model manifest and metadata** (`manifest.json`)
- **Model and preprocessing configurations**
- **Experiment results and evaluation metrics** (`results.json`)
- **Final Markdown and PDF reports**

The Python workflow writes outputs under the configured output directories, commonly within `outputs/`.

**Important:** exporting a trained model is not the same as deploying it as a live prediction API. PipeMind supports model artifact export for external use or deployment; this README does not claim that the experiment model is automatically published as a prediction service.

## Monitoring and Observability

The project includes Prometheus and Grafana configuration for metrics collection and visualization. Langfuse can be configured for LLM and application tracing. Availability depends on the deployment profile and environment configuration.

## Testing

Install development dependencies:

```bash
pip install -r requirements-dev.txt
```

Run the offline test suite:

```bash
python -m pytest -m "not e2b and not llm" -v
```

Run the complete test suite:

```bash
python -m pytest -v
```

Tests that require external LLM or E2B services need the corresponding credentials and configuration. Test commands alone do not imply that every test has passed in every environment.

## Project Documentation

For the full project description, requirements, design, workflow, and technical discussion, see the accompanying **PipeMind Project Documentation** PDF:

[Open PipeMind Project Documentation](PipeMind_Project_Documentation.pdf)

---

**PipeMind — From raw data to evaluated machine-learning experiments.**
