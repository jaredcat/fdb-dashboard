from collections.abc import Sequence
from typing import Any

MEANING: dict[str, str]

def classify(
    text: str,
    learned: Sequence[Any] = (),
    automatic: bool = False,
    *,
    letter: str = "",
    company: str = "",
) -> str: ...
def our_letters(state: dict[str, Any], request: dict[str, Any]) -> list[str]: ...
def teach(state: dict[str, Any], kind: str, phrase: str) -> dict[str, Any]: ...
def without_our_words(text: str, letters: list[str]) -> str: ...
