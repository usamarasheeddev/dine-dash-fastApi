import time
from typing import Any, Dict, Optional

class MemoryCache:
    def __init__(self):
        self._cache: Dict[str, Dict[str, Any]] = {}

    def get(self, key: str) -> Optional[Any]:
        entry = self._cache.get(key)
        if not entry:
            return None
        if time.time() > entry["expiry"]:
            self._cache.pop(key, None)
            return None
        return entry["value"]

    def set(self, key: str, value: Any, ttl_seconds: int = 60) -> None:
        self._cache[key] = {
            "value": value,
            "expiry": time.time() + ttl_seconds
        }

    def delete(self, key: str) -> None:
        self._cache.pop(key, None)

    def invalidate_customer_cache(self, company_id: int) -> None:
        prefix = f"customers:{company_id}:"
        keys_to_delete = [k for k in self._cache.keys() if k.startswith(prefix)]
        for k in keys_to_delete:
            self._cache.pop(k, None)

cache = MemoryCache()
