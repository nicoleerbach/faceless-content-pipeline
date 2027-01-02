class DomainError(Exception):
    """Base error for domain rule violations."""


class InvariantViolation(DomainError):
    """Raised when an aggregate would enter an illegal state."""


class QualityGateFailed(DomainError):
    """Raised when a compliance gate blocks the run."""


class ProvidersFailed(DomainError, RuntimeError):
    """Raised when every provider of a chain failed. Its message names each one and its kind of error only."""


class PublishSafetyCheckFailed(DomainError):
    """Raised when an upload targets the wrong channel or lands with the wrong privacy.

    Never retried: a retry could upload the same video again.
    """

    retryable = False


class ExternalOperationBlocked(DomainError):
    """Raised when a paid request or upload may already have happened.

    Never retried and never replaced by another provider: either could pay or post twice.
    """

    retryable = False


class ResumeRefused(DomainError):
    """Raised when a saved run may not continue as requested. The run itself is left unchanged."""

    retryable = False


class RunPaused(DomainError):
    """Raised when today's rules or setup do not allow the next external action.

    Never retried and never replaced by another provider. The run keeps its status,
    so it can be resumed once the rule allows it.
    """

    retryable = False


class PublishIncomplete(RunPaused):
    """Raised when some destinations of a run are not published yet. The finished ones keep their receipts."""
