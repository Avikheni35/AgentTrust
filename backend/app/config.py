from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    app_secret_key: str = "change-me"
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    database_url: str
    redis_url: str = "redis://localhost:6379/0"

    openai_api_key: str
    openai_llm_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_embedding_dimensions: int = 1536

    # JWT — AgentTrust issues its own tokens
    jwt_secret_key: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_hours: int = 8

    # Default admin seeded on first startup
    default_admin_email: str = "admin@agenttrust.io"
    default_admin_password: str = "Admin1234!"

    # Base URLs — used to build OAuth2 redirect URIs and frontend redirects
    api_base_url: str = "http://localhost:8000"
    frontend_url: str = "http://localhost:3000"

    # LLM provider — openai | azure_openai | anthropic | ollama
    llm_provider: str = "openai"

    # Azure OpenAI (required when llm_provider=azure_openai)
    azure_openai_api_key: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_deployment: str = "gpt-4o"
    azure_openai_embedding_deployment: str = "text-embedding-3-small"
    azure_openai_api_version: str = "2024-02-01"

    # Anthropic Claude (required when llm_provider=anthropic)
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-4-5"

    # Ollama — local LLM for air-gapped / on-prem deployments
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    ollama_embedding_model: str = "nomic-embed-text"

    # Outbound webhook for approval-required / decided events (optional)
    approval_webhook_url: str = ""

    # SMTP email notifications (optional — leave smtp_host empty to disable)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "agenttrust@your-domain.com"
    smtp_tls: bool = True
    smtp_starttls: bool = True  # False = use implicit TLS (port 465)

    default_chunk_size: int = 512
    default_chunk_overlap: int = 50
    max_retrieval_chunks: int = 8

    # Prometheus scrape token — set to enable /api/metrics/prometheus (leave empty to disable)
    prometheus_scrape_token: str = ""

    # Field-level encryption key for sensitive DB columns (AuthProvider, IdentityProvider credentials)
    # Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # Leave empty in dev (plaintext fallback). Required for production.
    field_encryption_key: str = ""


settings = Settings()
