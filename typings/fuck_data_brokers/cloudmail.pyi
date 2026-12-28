from typing import Any

PROVIDERS: dict[str, Any]

def connect(settings: dict[str, Any], interactive: bool = False) -> Any: ...
def verify_mailbox(actual: object, expected: str) -> None: ...

class Graph:
    address: str
    def __init__(self, token: str) -> None: ...
