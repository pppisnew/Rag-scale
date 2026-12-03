"""Domain exception hierarchy with stable error and exit codes."""

from typing import Any


class RBError(Exception):
    """Base error carrying a machine-readable code and process exit code."""

    default_code = "ERR_INTERNAL"
    default_exit_code = 1

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        exit_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code
        self.exit_code = self.default_exit_code if exit_code is None else exit_code
        self.details = details or {}


class ConfigError(RBError):
    """Raised when configuration loading or strict schema validation fails."""

    default_code = "ERR_CONFIG_INVALID"
    default_exit_code = 2


class ExternalAPIError(RBError):
    """Base error for remote model or corpus API failures."""

    default_code = "ERR_API_ERROR"
    default_exit_code = 3
    default_retryable = False

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        exit_code: int | None = None,
        details: dict[str, Any] | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message, code=code, exit_code=exit_code, details=details)
        self.retryable = self.default_retryable if retryable is None else retryable


class RateLimitError(ExternalAPIError):
    """Raised when HTTP 429 retries are exhausted."""

    default_code = "ERR_API_RATE_LIMIT"
    default_retryable = True


class APITimeoutError(ExternalAPIError):
    """Raised when an external API call exceeds timeout_s."""

    default_code = "ERR_API_TIMEOUT"
    default_retryable = True


class ConnectionResetAPIError(ExternalAPIError):
    """Raised when a remote endpoint resets or prematurely closes the connection."""

    default_code = "ERR_API_CONNECTION_RESET"
    default_retryable = True


class APIUnavailableError(ExternalAPIError):
    """Raised when an external API is unreachable, unauthorized, or returns non-2xx."""

    default_code = "ERR_API_UNAVAILABLE"
    default_retryable = False


class IndexUnavailableError(RBError):
    """Raised when a required sparse or dense index artifact is missing or corrupt."""

    default_code = "ERR_INDEX_UNAVAILABLE"
    default_exit_code = 4


class ValidationError(RBError):
    """Raised when corpus, chunk, gold, or AC validation fails."""

    default_code = "ERR_VALIDATION_FAILED"
    default_exit_code = 4


class StateConflictError(RBError):
    """Raised when an async run state transition or run lookup conflicts."""

    default_code = "ERR_STATE_CONFLICT"
    default_exit_code = 5
