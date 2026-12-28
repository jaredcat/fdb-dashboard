from typing import Any

PROVIDERS: dict[str, Any]

def connect(settings: dict[str, Any], interactive: bool = False) -> Any: ...
