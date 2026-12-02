"""BFF error mapping for the shared host-local metadata document."""

from ...storage.atomic_document import AtomicDocument as HostAtomicDocument
from .contracts import ApiError


class AtomicDocument(HostAtomicDocument):
    _error_type = ApiError
