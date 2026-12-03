"""Key-value storage for workflow state, backed by one JSON collection."""

from typing import Any

from registrar_agent.database.store import JsonStore


class JsonCollectionStore:
    """Persist JSON objects under string keys in one collection of a JsonStore."""

    def __init__(self, store: JsonStore, collection: str) -> None:
        self.store = store
        self.collection = collection

    def get(self, key: str) -> dict[str, Any] | None:
        value = self.store.get(self.collection, key)
        if value is not None:
            value.pop("schema_version", None)
        return value

    def values(self, prefix: str = "") -> list[dict[str, Any]]:
        values = [v for v in self.store.all(self.collection)
                  if str(v.get("_key", "")).startswith(prefix)]
        for value in values:
            value.pop("schema_version", None)
            value.pop("_key", None)
        return values

    def put(self, key: str, value: dict[str, Any]) -> None:
        self.store.put(self.collection, key, {"_key": key, **value})

    def delete(self, key: str) -> bool:
        return self.store.delete(self.collection, key)
