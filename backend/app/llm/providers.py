"""
LLM provider abstraction.

Set LLM_PROVIDER in .env to switch providers without code changes:
  openai        — OpenAI API (default)
  azure_openai  — Azure OpenAI Service
  anthropic     — Anthropic Claude API
  ollama        — Local Ollama (air-gapped / on-prem)

Each provider returns a LangChain BaseChatModel so it works as a drop-in
replacement everywhere ChatOpenAI was used.

Required packages per provider (install as needed):
  openai / azure_openai : openai langchain-openai   (already in requirements.txt)
  anthropic             : anthropic langchain-anthropic
  ollama                : langchain-ollama
"""
from __future__ import annotations

from app.config import settings


def get_chat_model(max_tokens: int | None = None):
    """Return a LangChain chat model for the configured LLM_PROVIDER."""
    provider = settings.llm_provider.lower()

    if provider == "openai":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=settings.openai_llm_model,
            api_key=settings.openai_api_key,
            temperature=0,
            max_tokens=max_tokens,
        )

    if provider == "azure_openai":
        try:
            from langchain_openai import AzureChatOpenAI
        except ImportError:
            raise ImportError("Install 'langchain-openai' for azure_openai provider")
        return AzureChatOpenAI(
            azure_deployment=settings.azure_openai_deployment,
            azure_endpoint=settings.azure_openai_endpoint,
            api_key=settings.azure_openai_api_key,
            api_version=settings.azure_openai_api_version,
            temperature=0,
            max_tokens=max_tokens,
        )

    if provider == "anthropic":
        try:
            from langchain_anthropic import ChatAnthropic
        except ImportError:
            raise ImportError("Install 'langchain-anthropic' for anthropic provider")
        return ChatAnthropic(
            model=settings.anthropic_model,
            api_key=settings.anthropic_api_key,
            temperature=0,
            max_tokens=max_tokens,
        )

    if provider == "ollama":
        try:
            from langchain_ollama import ChatOllama
        except ImportError:
            raise ImportError("Install 'langchain-ollama' for ollama provider")
        return ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            temperature=0,
            num_predict=max_tokens,
        )

    raise ValueError(
        f"Unknown LLM_PROVIDER '{provider}'. "
        "Valid options: openai, azure_openai, anthropic, ollama"
    )


async def embed_text(text: str) -> list[float]:
    """Embed a string using the configured provider's embedding model."""
    provider = settings.llm_provider.lower()

    if provider in ("openai", "anthropic"):
        # Anthropic has no embedding API; fall back to OpenAI embeddings
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        response = await client.embeddings.create(
            model=settings.openai_embedding_model,
            input=text,
            dimensions=settings.openai_embedding_dimensions,
        )
        return response.data[0].embedding

    if provider == "azure_openai":
        from openai import AsyncAzureOpenAI
        client = AsyncAzureOpenAI(
            azure_endpoint=settings.azure_openai_endpoint,
            api_key=settings.azure_openai_api_key,
            api_version=settings.azure_openai_api_version,
        )
        response = await client.embeddings.create(
            model=settings.azure_openai_embedding_deployment,
            input=text,
        )
        return response.data[0].embedding

    if provider == "ollama":
        import httpx
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{settings.ollama_base_url}/api/embeddings",
                json={"model": settings.ollama_embedding_model, "prompt": text},
            )
            resp.raise_for_status()
            return resp.json()["embedding"]

    raise ValueError(f"Unknown LLM_PROVIDER '{provider}'")
