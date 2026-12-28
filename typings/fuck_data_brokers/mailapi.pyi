from typing import Any

def message_id(value: str) -> str: ...
def request(
    host: str,
    path: str,
    headers: dict[str, str],
    body: object = None,
    expect: tuple[int, ...] = (200,),
    raw: bool = False,
    limit: int = 1048576,
) -> Any: ...
