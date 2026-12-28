from collections.abc import Iterable
from typing import Any

State = dict[str, Any]

HELD: str
LETTERS_WARNING: str
REFUSED: str
SILENCE_DAYS: int

def accept_letters_warning(state: State) -> None: ...
def first_wait(law: str, sent: float) -> int: ...
def held(state: State) -> dict[str, str]: ...
def needs_letters_warning(state: State) -> bool: ...
def record_sent(state: State, refs: Iterable[str]) -> object: ...
def request_states(state: State) -> dict[str, str]: ...
def routine(
    state: State, limit: int = 20, send: bool = False, read: bool = False
) -> dict[str, Any]: ...
def send_all(
    state: State,
    limit: int = 20,
    password: str | None = None,
    interactive: bool = False,
    first_letters: bool = True,
    *,
    first_refs: Iterable[str] | None = None,
    scheduled: bool = False,
) -> list[str]: ...
def send_queue(
    state: State,
    limit: int,
    first_letters: bool = True,
    *,
    first_refs: Iterable[str] | None = None,
    scheduled: bool = False,
) -> list[dict[str, Any]]: ...
def set_their_ref(state: State, ref: str, number: str) -> dict[str, Any]: ...
def waiting_for_reply(request: dict[str, Any]) -> bool: ...
