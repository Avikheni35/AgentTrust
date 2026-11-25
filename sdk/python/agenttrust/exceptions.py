class AgentTrustError(Exception):
    """Base error for all AgentTrust SDK errors."""


class AuthError(AgentTrustError):
    """Authentication failed or token expired."""


class PolicyDeniedError(AgentTrustError):
    """Request was blocked by an active policy."""

    def __init__(self, message: str, policy_name: str | None = None):
        super().__init__(message)
        self.policy_name = policy_name


class ApprovalRequiredError(AgentTrustError):
    """Request requires human approval before it can proceed."""

    def __init__(self, message: str, task_id: str, policy_name: str | None = None):
        super().__init__(message)
        self.task_id = task_id
        self.policy_name = policy_name


class NotFoundError(AgentTrustError):
    """Requested resource not found."""


class ServerError(AgentTrustError):
    """Unexpected server-side error."""

    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code
