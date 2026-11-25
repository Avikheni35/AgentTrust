import os


class Settings:
    # AgentTrust backend connection
    at_url: str = os.getenv("AT_URL", "http://localhost:8000")
    at_token: str = os.getenv("AT_TOKEN", "")

    # AgentTrust login credentials — bridge logs in on startup to get a JWT
    at_username: str = os.getenv("AT_USERNAME", "")
    at_password: str = os.getenv("AT_PASSWORD", "")

    # Keycloak realm (kept for MCP server identity decoding if still needed)
    at_keycloak_realm: str = os.getenv("AT_KEYCLOAK_REALM", "agenttrust")
    at_keycloak_client_id: str = os.getenv("AT_KEYCLOAK_CLIENT_ID", "agenttrust-frontend")
    at_keycloak_url: str = os.getenv("AT_KEYCLOAK_URL", "")

    # Legacy single-API support
    api_url: str = os.getenv("API_URL", "")
    api_auth_type: str = os.getenv("API_AUTH_TYPE", "api_key")
    api_key: str = os.getenv("API_KEY", "")
    api_key_header: str = os.getenv("API_KEY_HEADER", "X-API-Key")
    api_bearer_token: str = os.getenv("API_BEARER_TOKEN", "")
    api_username: str = os.getenv("API_USERNAME", "")
    api_password: str = os.getenv("API_PASSWORD", "")
    api_login_path: str = os.getenv("API_LOGIN_PATH", "/api/auth/login")
    api_token_field: str = os.getenv("API_TOKEN_FIELD", "accessToken")
    api_login_username_field: str = os.getenv("API_LOGIN_USERNAME_FIELD", "username")
    api_login_tenant_code: str = os.getenv("API_LOGIN_TENANT_CODE", "")
    api_spec_url: str = os.getenv("API_SPEC_URL", "")

    integrations_json: str = os.getenv("INTEGRATIONS", "")

    llm_backend: str = os.getenv("LLM_BACKEND", "cloud")
    llm_model: str = os.getenv("LLM_MODEL", "gpt-4o-mini")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")

    ollama_url: str = os.getenv("OLLAMA_URL", "http://localhost:11434")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "llama3.2")

    bridge_port: int = int(os.getenv("BRIDGE_PORT", "3010"))
    bridge_callback_url: str = os.getenv("BRIDGE_CALLBACK_URL", "http://host.docker.internal:3010")
    tool_state_file: str = os.getenv("TOOL_STATE_FILE", "/data/tools.json")


settings = Settings()
