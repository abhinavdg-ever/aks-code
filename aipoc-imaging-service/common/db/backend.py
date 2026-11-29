"""The storage layer's backend contract.

Every function in ``common.db`` takes a ``conn``: a ``StoreBackend``. The function calls the
method of the same name on it, so a backend is one class with one method per ``common.db``
function, same arguments minus ``conn``.

Backends: ``CosmosStore`` (Azure Cosmos DB); ``MemoryStore`` (tests, --skip-db-write).
"""
from __future__ import annotations


class StoreBackend:
    """Marker base class for the storage backends. Subclasses implement the ``common.db``
    functions as methods (without the ``conn`` argument)."""

    name = "backend"
