from langchain_openai import ChatOpenAI

from config.settings import (
    AgentLLMConfig,
    Settings,
    settings,
)


PROVIDER_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
}


def create_chat_model(
    agent_config: AgentLLMConfig,
    app_settings: Settings = settings,
    *,
    max_tokens: int | None = None,
) -> ChatOpenAI:
    provider = (agent_config.provider or "").strip().lower()
    model = agent_config.model

    if not provider:
        raise ValueError("LLM provider is not configured.")

    if not model:
        raise ValueError("LLM model is not configured.")

    provider_config = app_settings.get_provider_config(provider)

    if not provider_config.api_key:
        raise ValueError(
            f"API key is missing for provider: {provider}"
        )

    base_url = provider_config.base_url or PROVIDER_BASE_URLS.get(provider)
    if not base_url:
        raise ValueError(
            f"Unsupported LLM provider '{provider}'. Configure its OpenAI-compatible "
            "API endpoint with <PROVIDER>_BASE_URL."
        )

    return ChatOpenAI(
        model=model,
        api_key=provider_config.api_key,
        base_url=base_url,
        temperature=0,
        max_tokens=max_tokens,
        timeout=app_settings.runtime.llm_request_timeout,
        max_retries=app_settings.runtime.llm_max_retries,
    )
