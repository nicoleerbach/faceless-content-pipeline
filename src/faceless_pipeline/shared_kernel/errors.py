class DomainError(Exception):
    """Base error for domain rule violations."""


class InvariantViolation(DomainError):
    """Raised when an aggregate would enter an illegal state."""


class QualityGateFailed(DomainError):
    """Raised when a compliance gate blocks the run."""
