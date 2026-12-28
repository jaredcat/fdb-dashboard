from collections.abc import Callable
from typing import Any

State = dict[str, Any]

def attempt(action: Callable[[], object], gap: str = "") -> int: ...
def do_fix(state: State, text: str, email: str | None, page: str | None, undo: bool) -> object: ...
def do_skip(state: State, text: str, undo: bool) -> object: ...

BROKER_REGIONS: dict[str, set[str]]
