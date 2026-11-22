import os


class Settings:
    # AgentTrust cloud connection
    at_url: str = os.getenv("AT_URL", "http://localhost:8000")
    at_token: str = os.getenv("AT_TOKEN", "")

    # Legacy single-API support (backwards compatible)
    api_url: str = os.getenv("API_URL", "")
    api_auth_type: str = os.getenv("API_AUTH_TYPE", "api_key")
    api_key: str = os.getenv("API_KEY", "")
    api_key_header: str = os.getenv("API_KEY_HEADER", "X-API-Key")
    api_bearer_token: str = os.getenv("API_BEARER_TOKEN", "")
    api_username: str = os.getenv("API_USERNAME", "")
    api_password: str = os.getenv("API_PASSWORD", "")
    api_login_path: str = os.getenv("API_LOGIN_PATH", "/api/auth/login")
    api_token_field: str = os.getenv("API_TOKEN_FIELD", "accessToken")

    # Multi-integration: JSON array of integration configs
    # [{"name":"ERP","url":"http://erp:8080","auth_type":"api_key","api_key":"xxx"}, ...]
    integrations_json: str = os.getenv("INTEGRATIONS", "")

    # LLM backend for answer generation
    llm_backend: str = os.getenv("LLM_BACKEND", "cloud")   # cloud | local | none
    llm_model: str = os.getenv("LLM_MODEL", "gpt-4o-mini")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")

    # Local LLM via Ollama (used when llm_backend=local)
    ollama_url: str = os.getenv("OLLAMA_URL", "http://localhost:11434")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "llama3.2")

    # Bridge
    bridge_port: int = int(os.getenv("BRIDGE_PORT", "3010"))
    bridge_callback_url: str = os.getenv("BRIDGE_CALLBACK_URL", "http://host.docker.internal:3010")
    tool_state_file: str = os.getenv("TOOL_STATE_FILE", "/data/tools.json")


settings = Settings()
