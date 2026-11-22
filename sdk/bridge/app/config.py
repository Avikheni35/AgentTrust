import os


class Settings:
    # AgentTrust connection
    at_url: str = os.getenv("AT_URL", "http://localhost:8000")
    at_token: str = os.getenv("AT_TOKEN", "")

    # Client's target API
    api_url: str = os.getenv("API_URL", "")
    api_auth_type: str = os.getenv("API_AUTH_TYPE", "api_key")  # api_key | bearer | basic | jwt_login
    api_key: str = os.getenv("API_KEY", "")
    api_key_header: str = os.getenv("API_KEY_HEADER", "X-API-Key")
    api_bearer_token: str = os.getenv("API_BEARER_TOKEN", "")
    api_username: str = os.getenv("API_USERNAME", "")
    api_password: str = os.getenv("API_PASSWORD", "")
    api_login_path: str = os.getenv("API_LOGIN_PATH", "/api/auth/login")
    api_token_field: str = os.getenv("API_TOKEN_FIELD", "accessToken")

    # Bridge settings
    bridge_port: int = int(os.getenv("BRIDGE_PORT", "3010"))
    tool_state_file: str = os.getenv("TOOL_STATE_FILE", "/data/tools.json")
    # URL AgentTrust uses to call back into this bridge (must be reachable from AgentTrust)
    bridge_callback_url: str = os.getenv("BRIDGE_CALLBACK_URL", "http://host.docker.internal:3010")


settings = Settings()
