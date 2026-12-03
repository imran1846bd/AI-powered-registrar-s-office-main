"""Shared application exceptions."""


class RegistrarError(Exception):
    """Base class for expected, user-explainable failures."""


class AccessDenied(RegistrarError):
    """The requester may not perform this action on this record."""


class ToolNotPermitted(RegistrarError):
    """An agent asked for a tool outside its allowed list."""


class NotFound(RegistrarError):
    """A referenced student, course, or section does not exist."""


class ValidationFailed(RegistrarError):
    """A business rule rejected the requested change."""


class InvalidModelOutput(RegistrarError):
    """The language model's answer was not in the expected format."""


class ModelUnavailable(RegistrarError):
    """The language model server could not be reached or did not answer."""
