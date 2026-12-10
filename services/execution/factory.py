from __future__ import annotations

from langchain_openai import ChatOpenAI

from config.settings import Settings, settings
from services.execution import E2BSandboxAdapter, LLMCodeGenerator
from services.llm.factory import create_chat_model


FALLBACK_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
}


def create_code_generator(app_settings: Settings = settings) -> LLMCodeGenerator:
    config = app_settings.execution_llm
    if config.provider and config.model:
        llm = create_chat_model(config, app_settings, max_tokens=8192)
        return LLMCodeGenerator(llm)

    fallback = app_settings.fallback_llm
    if fallback.provider and fallback.model and fallback.api_key:
        base_url = fallback.base_url or FALLBACK_BASE_URLS.get(fallback.provider.lower())
        if not base_url:
            raise ValueError("FALLBACK_LLM_BASE_URL is required for this provider.")
        llm = ChatOpenAI(
            model=fallback.model,
            api_key=fallback.api_key,
            base_url=base_url,
            temperature=0,
            max_tokens=8192,
        )
        return LLMCodeGenerator(llm)

    raise ValueError(
        "Configure EXECUTION_LLM_PROVIDER and EXECUTION_LLM_MODEL, or configure "
        "FALLBACK_LLM_PROVIDER, FALLBACK_LLM_MODEL, FALLBACK_LLM_API_KEY, and its base URL."
    )


def create_e2b_sandbox(app_settings: Settings = settings) -> E2BSandboxAdapter:
    if not app_settings.e2b.api_key:
        raise ValueError("E2B_API_KEY is missing from the environment.")
    return E2BSandboxAdapter(
        api_key=app_settings.e2b.api_key,
        template_id=app_settings.e2b.template_id,
        timeout=app_settings.e2b.timeout,
    )


def _chat_for(primary, fallback_cfg, app_settings, *, max_tokens):
    """Primary agent config, else the documented fallback agent config."""
    cfg = primary if (primary.provider and primary.model) else fallback_cfg
    return create_chat_model(cfg, app_settings, max_tokens=max_tokens), cfg


def create_execution_agent(app_settings: Settings = settings, *, tracer=None, output_dir=None):
    """Build the single tool-using Execution Agent (LLM + E2B session runtime)."""
    from agents.execution.agent import ExecutionAgent
    from services.execution.sandbox_session import E2BSandboxSession
    if not app_settings.e2b.api_key:
        raise ValueError("E2B_API_KEY is missing from the environment.")
    llm, cfg = _chat_for(app_settings.coding_llm, app_settings.execution_llm, app_settings, max_tokens=8192)
    return ExecutionAgent(llm=llm, max_repairs=app_settings.coding_max_repairs, tracer=tracer,
        model_label=cfg.model, provider_label=cfg.provider, output_dir=output_dir,
        session_factory=lambda: E2BSandboxSession(api_key=app_settings.e2b.api_key,
                                                  template_id=app_settings.e2b.template_id,
                                                  timeout=app_settings.e2b.timeout))


def create_optimization_planner(app_settings: Settings = settings, *, tracer=None):
    """Independent Optimization Planner. OPTIMIZATION_LLM_* -> else PLANNING_LLM_*."""
    from agents.optimization.planner import OptimizationPlanner
    llm, cfg = _chat_for(app_settings.optimization_llm, app_settings.planning_llm, app_settings, max_tokens=8000)
    return OptimizationPlanner(llm, tracer=tracer, model_label=cfg.model, provider_label=cfg.provider)
