class DomainError(Exception):
    """Base error for domain rule violations."""


class InvariantViolation(DomainError):
    """Raised when an aggregate would enter an illegal state."""


class QualityGateFailed(DomainError):
    """Raised when a compliance gate blocks the run."""


class PublishSafetyCheckFailed(DomainError):
    """Raised when an upload targets the wrong channel or lands with the wrong privacy.

    Never retried: a retry could upload the same video again.
    """

    retryable = False
