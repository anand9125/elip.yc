"""Errors the gateway raises. All are ``AppError``s, so the API maps them to JSON."""

from __future__ import annotations

from app.core.errors import AppError, ServiceUnavailableError, UpstreamError


class LlmConfigError(AppError):
    status_code = 500
    code = "llm_not_configured"
    default_message = "The LLM provider is not configured."


class LlmError(UpstreamError):
    """The provider failed after every retry, or refused the request."""

    code = "llm_error"
    default_message = "The language model call failed."

    def __init__(self, message: str | None = None, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.attempts = 1  # set by the gateway to the attempts actually made


class StructuredOutputError(LlmError):
    """The model's output did not validate, even after the repair retry."""

    code = "llm_invalid_output"
    default_message = "The language model returned output that does not fit the schema."


class EmbeddingError(UpstreamError):
    code = "embedding_error"
    default_message = "The embedding call failed."


class EmbeddingRequestError(EmbeddingError):
    """One HTTP request to the embedding server failed. ``status`` is None for
    network errors and timeouts."""

    def __init__(self, message: str, *, status: int | None, attempts: int = 1) -> None:
        super().__init__(message)
        self.status = status
        self.attempts = attempts


class EmbeddingInputError(EmbeddingError):
    """Some inputs cannot be embedded (empty, or rejected by the server).

    ``indices`` are the positions of the bad inputs in the list passed to
    ``embed``. ``vectors`` has the same length as that list, with None at the
    bad positions, so a bulk caller can keep the good ones.
    """

    code = "embedding_bad_input"
    status_code = 422

    def __init__(self, indices: list[int], vectors: list[list[float] | None]) -> None:
        super().__init__(f"{len(indices)} input(s) could not be embedded: positions {indices[:20]}")
        self.indices = indices
        self.vectors = vectors
        self.details = {"indices": indices}


class EmbeddingQueueFullError(ServiceUnavailableError):
    """The interactive lane is full. Shed load now instead of queueing a user."""

    code = "embedding_queue_full"
    default_message = "The embedding service is busy. Try again shortly."
