from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import os
import shutil
import sys
import time

from dotenv import dotenv_values, find_dotenv, load_dotenv

BUILTIN_PROVIDER_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
}


@dataclass(frozen=True)
class AgentLLMConfig:
    provider: str | None
    model: str | None


@dataclass(frozen=True)
class ProviderConfig:
    api_key: str | None
    base_url: str | None


@dataclass(frozen=True)
class FallbackLLMConfig:
    provider: str | None
    model: str | None
    api_key: str | None
    base_url: str | None


@dataclass(frozen=True)
class E2BConfig:
    api_key: str | None
    template_id: str | None
    timeout: int = 900


@dataclass(frozen=True)
class LangfuseConfig:
    public_key: str | None
    secret_key: str | None
    host: str | None


@dataclass(frozen=True)
class DatasetLimitsConfig:
    max_file_size_mb: int = 100
    max_rows: int = 500_000
    max_columns: int = 500

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024


@dataclass(frozen=True)
class LoggingConfig:
    level: str = "INFO"
    format: str = "text"  # "text" | "json"
    log_dir: Path = Path("logs")
    log_to_file: bool = True


@dataclass(frozen=True)
class MetricsConfig:
    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8000


@dataclass(frozen=True)
class AiServiceConfig:
    host: str = "0.0.0.0"
    port: int = 8001
    api_key: str | None = None


@dataclass(frozen=True)
class AppRuntimeConfig:
    app_env: str = "development"
    temp_dir: Path = Path("tmp")
    temp_file_retention_hours: int = 24
    auto_cleanup_temp_files: bool = True
    sandbox_max_concurrent: int = 1
    sandbox_auto_cleanup: bool = True
    llm_request_timeout: int = 120
    llm_max_retries: int = 3
    llm_retry_base_delay: int = 2
    llm_retry_max_delay: int = 60
    llm_max_concurrent_requests: int = 2
    workflow_max_duration_seconds: int = 3600
    workflow_max_concurrent: int = 1
    workflow_recovery_enabled: bool = True
    log_redact_secrets: bool = True
    log_retention_days: int = 14
    healthcheck_enabled: bool = True
    healthcheck_timeout_seconds: int = 10


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    val = raw.strip().lower()
    if val in {"1", "true", "yes", "on"}:
        return True
    if val in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean setting value: {raw!r}")


@dataclass(frozen=True)
class Settings:
    assessment_llm: AgentLLMConfig
    planning_llm: AgentLLMConfig
    execution_llm: AgentLLMConfig
    critic_llm: AgentLLMConfig
    reporting_llm: AgentLLMConfig
    coding_llm: AgentLLMConfig
    optimization_llm: AgentLLMConfig

    fallback_llm: FallbackLLMConfig
    e2b: E2BConfig
    langfuse: LangfuseConfig

    max_revisions: int
    random_state: int
    # Global cap on extra trainings per Experiment in one optimization round.
    optimization_max_trainings: int
    # Max repair attempts the Execution Agent may spend per model.
    coding_max_repairs: int

    output_dir: Path
    tracking_dir: Path

    data_dir: Path = Path("data")
    uploads_dir: Path = Path("data/uploads")
    processed_dir: Path = Path("data/processed")
    artifacts_dir: Path = Path("outputs/artifacts")
    reports_dir: Path = Path("outputs/reports")

    sandbox_preflight: bool = True
    pdf_agent_mode: str = "auto"

    dataset_limits: DatasetLimitsConfig = DatasetLimitsConfig()
    logging: LoggingConfig = LoggingConfig()
    metrics: MetricsConfig = MetricsConfig()
    ai_service: AiServiceConfig = AiServiceConfig()
    runtime: AppRuntimeConfig = AppRuntimeConfig()

    @classmethod
    def from_env(cls) -> "Settings":
        shell_before = {k: os.environ.get(k) for k in ("E2B_TEMPLATE_ID", "E2B_API_KEY")}
        env_file = find_dotenv(usecwd=True)
        load_dotenv()
        for key, shell_value in shell_before.items():
            file_value = dotenv_values(env_file).get(key) if env_file else None
            if shell_value and file_value and shell_value != file_value:
                shown = (lambda v: v) if key == "E2B_TEMPLATE_ID" else (lambda v: "<hidden>")
                print(
                    f"WARNING: {key} is set in your shell ({shown(shell_value)}) and differs from {env_file} "
                    f"({shown(file_value)}). The SHELL value is used (python-dotenv does not override it). "
                    f"Run `unset {key}` or fix the shell/.env so the intended E2B template is used.",
                    file=sys.stderr,
                )

        def get_value(name: str) -> str | None:
            value = os.getenv(name, "").strip()
            return value or None

        def get_int(name: str, default: int) -> int:
            raw = os.getenv(name, "").strip()
            value = raw if raw else str(default)
            try:
                return int(value)
            except ValueError as exc:
                raise ValueError(f"{name} must be an integer.") from exc

        def get_agent_config(name: str) -> AgentLLMConfig:
            return AgentLLMConfig(
                provider=get_value(f"{name}_LLM_PROVIDER"),
                model=get_value(f"{name}_LLM_MODEL"),
            )

        max_revisions = get_int("MAX_REVISIONS", 1)
        if max_revisions < 0:
            raise ValueError("MAX_REVISIONS cannot be negative.")

        optimization_max_trainings = get_int("OPTIMIZATION_MAX_TRAININGS", 3)
        if optimization_max_trainings < 0:
            raise ValueError("OPTIMIZATION_MAX_TRAININGS cannot be negative.")

        coding_max_repairs = get_int("CODING_MAX_REPAIRS", 2)
        if coding_max_repairs < 0:
            raise ValueError("CODING_MAX_REPAIRS cannot be negative.")

        e2b_timeout = get_int("E2B_TIMEOUT", 900)
        if e2b_timeout < 10 or e2b_timeout > 3600:
            raise ValueError("E2B_TIMEOUT must be between 10 and 3600 seconds.")

        max_size_mb = get_int("MAX_DATASET_SIZE_MB", 100)
        max_rows = get_int("MAX_DATASET_ROWS", 500_000)
        max_cols = get_int("MAX_DATASET_COLUMNS", 500)
        if max_size_mb < 1 or max_rows < 1 or max_cols < 2:
            raise ValueError("Dataset limits (MAX_DATASET_SIZE_MB, MAX_DATASET_ROWS, MAX_DATASET_COLUMNS) must be positive.")

        log_level = (get_value("LOG_LEVEL") or "INFO").upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"LOG_LEVEL must be one of DEBUG, INFO, WARNING, ERROR, CRITICAL (got {log_level!r}).")

        log_format = (get_value("LOG_FORMAT") or "text").lower()
        if log_format not in {"text", "json"}:
            raise ValueError(f"LOG_FORMAT must be 'text' or 'json' (got {log_format!r}).")

        pdf_agent_mode = (get_value("PDF_AGENT_MODE") or "auto").lower()
        if pdf_agent_mode not in {"auto", "agent", "template"}:
            raise ValueError(f"PDF_AGENT_MODE must be auto, agent, or template (got {pdf_agent_mode!r}).")

        metrics_port = get_int("PROMETHEUS_METRICS_PORT", 8000)
        if not (1 <= metrics_port <= 65535):
            raise ValueError("PROMETHEUS_METRICS_PORT must be between 1 and 65535.")

        ai_service_port = get_int("AI_SERVICE_PORT", 8001)
        if not (1 <= ai_service_port <= 65535):
            raise ValueError("AI_SERVICE_PORT must be between 1 and 65535.")

        data_dir = Path(get_value("DATA_DIR") or "data")
        output_dir = Path(get_value("OUTPUT_DIR") or "outputs")
        uploads_dir = Path(get_value("UPLOADS_DIR") or (data_dir / "uploads"))
        processed_dir = Path(get_value("PROCESSED_DIR") or (data_dir / "processed"))
        artifacts_dir = Path(get_value("ARTIFACTS_DIR") or (output_dir / "artifacts"))
        reports_dir = Path(get_value("REPORTS_DIR") or (output_dir / "reports"))
        tracking_dir = Path(get_value("TRACKING_DIR") or "tracking")
        log_dir = Path(get_value("LOG_DIR") or "logs")

        return cls(
            assessment_llm=get_agent_config("ASSESSMENT"),
            planning_llm=get_agent_config("PLANNING"),
            execution_llm=get_agent_config("EXECUTION"),
            critic_llm=get_agent_config("CRITIC"),
            reporting_llm=get_agent_config("REPORTING"),
            coding_llm=get_agent_config("CODING"),
            optimization_llm=get_agent_config("OPTIMIZATION"),
            fallback_llm=FallbackLLMConfig(
                provider=get_value("FALLBACK_LLM_PROVIDER"),
                model=get_value("FALLBACK_LLM_MODEL"),
                api_key=get_value("FALLBACK_LLM_API_KEY"),
                base_url=get_value("FALLBACK_LLM_BASE_URL"),
            ),
            e2b=E2BConfig(
                api_key=get_value("E2B_API_KEY"),
                template_id=get_value("E2B_TEMPLATE_ID"),
                timeout=e2b_timeout,
            ),
            langfuse=LangfuseConfig(
                public_key=get_value("LANGFUSE_PUBLIC_KEY"),
                secret_key=get_value("LANGFUSE_SECRET_KEY"),
                host=get_value("LANGFUSE_BASE_URL") or get_value("LANGFUSE_HOST"),
            ),
            max_revisions=max_revisions,
            random_state=get_int("RANDOM_STATE", 42),
            optimization_max_trainings=optimization_max_trainings,
            coding_max_repairs=coding_max_repairs,
            output_dir=output_dir,
            tracking_dir=tracking_dir,
            data_dir=data_dir,
            uploads_dir=uploads_dir,
            processed_dir=processed_dir,
            artifacts_dir=artifacts_dir,
            reports_dir=reports_dir,
            sandbox_preflight=_parse_bool(os.getenv("SANDBOX_PREFLIGHT"), True),
            pdf_agent_mode=pdf_agent_mode,
            dataset_limits=DatasetLimitsConfig(
                max_file_size_mb=max_size_mb,
                max_rows=max_rows,
                max_columns=max_cols,
            ),
            logging=LoggingConfig(
                level=log_level,
                format=log_format,
                log_dir=log_dir,
                log_to_file=_parse_bool(os.getenv("LOG_TO_FILE"), True),
            ),
            metrics=MetricsConfig(
                enabled=_parse_bool(os.getenv("PROMETHEUS_METRICS_ENABLED"), True),
                host=get_value("PROMETHEUS_METRICS_HOST") or "0.0.0.0",
                port=metrics_port,
            ),
            ai_service=AiServiceConfig(
                host=get_value("AI_SERVICE_HOST") or "0.0.0.0",
                port=ai_service_port,
                api_key=get_value("AI_SERVICE_API_KEY") or get_value("INTERNAL_AI_SERVICE_KEY"),
            ),
            runtime=AppRuntimeConfig(
                app_env=(get_value("APP_ENV") or "development").lower(),
                temp_dir=Path(get_value("TEMP_DIR") or "tmp"),
                temp_file_retention_hours=max(1, get_int("TEMP_FILE_RETENTION_HOURS", 24)),
                auto_cleanup_temp_files=_parse_bool(os.getenv("AUTO_CLEANUP_TEMP_FILES"), True),
                sandbox_max_concurrent=max(1, get_int("SANDBOX_MAX_CONCURRENT", 1)),
                sandbox_auto_cleanup=_parse_bool(os.getenv("SANDBOX_AUTO_CLEANUP"), True),
                llm_request_timeout=max(10, get_int("LLM_REQUEST_TIMEOUT", 120)),
                llm_max_retries=max(0, get_int("LLM_MAX_RETRIES", 3)),
                llm_retry_base_delay=max(1, get_int("LLM_RETRY_BASE_DELAY", 2)),
                llm_retry_max_delay=max(5, get_int("LLM_RETRY_MAX_DELAY", 60)),
                llm_max_concurrent_requests=max(1, get_int("LLM_MAX_CONCURRENT_REQUESTS", 2)),
                workflow_max_duration_seconds=max(60, get_int("WORKFLOW_MAX_DURATION_SECONDS", 3600)),
                workflow_max_concurrent=max(1, get_int("WORKFLOW_MAX_CONCURRENT", 1)),
                workflow_recovery_enabled=_parse_bool(os.getenv("WORKFLOW_RECOVERY_ENABLED"), True),
                log_redact_secrets=_parse_bool(os.getenv("LOG_REDACT_SECRETS"), True),
                log_retention_days=max(1, get_int("LOG_RETENTION_DAYS", 14)),
                healthcheck_enabled=_parse_bool(os.getenv("HEALTHCHECK_ENABLED"), True),
                healthcheck_timeout_seconds=max(1, get_int("HEALTHCHECK_TIMEOUT_SECONDS", 10)),
            ),
        )

    @staticmethod
    def get_provider_config(provider: str) -> ProviderConfig:
        prefix = provider.strip().upper().replace("-", "_")
        return ProviderConfig(
            api_key=get_value_from_env(f"{prefix}_API_KEY"),
            base_url=get_value_from_env(f"{prefix}_BASE_URL"),
        )


def get_value_from_env(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


def get_agent_max_tokens(agent: str, default: int) -> int:
    """Output-token budget per agent; override with <AGENT>_LLM_MAX_TOKENS."""
    raw = os.getenv(f"{agent}_LLM_MAX_TOKENS", "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{agent}_LLM_MAX_TOKENS must be an integer.") from exc
    if value < 1000:
        raise ValueError(f"{agent}_LLM_MAX_TOKENS must be at least 1000.")
    return value


def validate_startup_config(
    app_settings: Settings,
    *,
    require_e2b: bool = True,
    require_llms: bool = True,
) -> list[str]:
    """Return actionable configuration errors before starting a workflow or service."""
    errors: list[str] = []

    if require_e2b and not app_settings.e2b.api_key:
        errors.append("E2B_API_KEY is missing. Set your E2B API key in .env.")

    if require_llms:
        required_agents = [
            ("ASSESSMENT", app_settings.assessment_llm, None),
            ("PLANNING", app_settings.planning_llm, None),
            ("EXECUTION", app_settings.execution_llm, None),
            ("CRITIC", app_settings.critic_llm, None),
            ("CODING", app_settings.coding_llm, app_settings.execution_llm),
            ("OPTIMIZATION", app_settings.optimization_llm, app_settings.planning_llm),
        ]
        checked_providers: set[str] = set()
        for name, cfg, fallback_cfg in required_agents:
            effective = cfg if (cfg.provider and cfg.model) else fallback_cfg
            if effective is None or not effective.provider or not effective.model:
                errors.append(
                    f"{name}_LLM_PROVIDER and {name}_LLM_MODEL must be set in .env."
                )
                continue
            provider = effective.provider.strip().lower()
            if provider not in checked_providers:
                checked_providers.add(provider)
                p_cfg = app_settings.get_provider_config(provider)
                prefix = provider.upper().replace("-", "_")
                if not p_cfg.api_key:
                    errors.append(
                        f"{prefix}_API_KEY is missing for provider '{provider}' (required by {name})."
                    )
                if not p_cfg.base_url and provider not in BUILTIN_PROVIDER_BASE_URLS:
                    errors.append(
                        f"{prefix}_BASE_URL is missing for custom OpenAI-compatible provider '{provider}'."
                    )

        # Reporting LLM is optional (PDFReportService falls back to deterministic template),
        # but if a provider/model is partially set or provider key missing, validate cleanly.
        rep = app_settings.reporting_llm
        if (rep.provider and not rep.model) or (rep.model and not rep.provider):
            errors.append(
                "REPORTING_LLM_PROVIDER and REPORTING_LLM_MODEL must both be set (or both left empty for deterministic PDF fallback)."
            )

    if bool(app_settings.langfuse.public_key) != bool(app_settings.langfuse.secret_key):
        errors.append(
            "Both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY must be set to enable Langfuse tracing."
        )

    return errors


def validate_or_raise(
    app_settings: Settings | None = None,
    *,
    require_e2b: bool = True,
    require_llms: bool = True,
) -> Settings:
    cfg = app_settings or settings
    errors = validate_startup_config(cfg, require_e2b=require_e2b, require_llms=require_llms)
    if errors:
        raise ValueError("Configuration validation failed:\n- " + "\n- ".join(errors))
    return cfg


def ensure_runtime_directories(app_settings: Settings | None = None) -> None:
    """Create the standard local deployment directories if they do not exist."""
    cfg = app_settings or settings
    for path in (
        cfg.data_dir,
        cfg.uploads_dir,
        cfg.processed_dir,
        cfg.output_dir,
        cfg.output_dir / "experiments",
        cfg.artifacts_dir,
        cfg.reports_dir,
        cfg.tracking_dir,
        cfg.logging.log_dir,
        cfg.runtime.temp_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)


def cleanup_expired_temp_files(app_settings: Settings | None = None) -> int:
    """Remove temporary files older than TEMP_FILE_RETENTION_HOURS from runtime temp_dir."""
    cfg = app_settings or settings
    temp_dir = cfg.runtime.temp_dir
    if not temp_dir.exists() or not cfg.runtime.auto_cleanup_temp_files:
        return 0

    cutoff = time.time() - (cfg.runtime.temp_file_retention_hours * 3600)
    removed = 0
    for entry in temp_dir.iterdir():
        try:
            if entry.stat().st_mtime < cutoff:
                if entry.is_dir():
                    shutil.rmtree(entry, ignore_errors=True)
                else:
                    entry.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed


def reload_settings() -> Settings:
    global settings
    settings = Settings.from_env()
    return settings


settings = Settings.from_env()
