from collections.abc import Callable, Iterator
from email.message import EmailMessage

class Gmail:
    address: str
    host: str
    base: str
    headers: dict[str, str]
    def __init__(self, token: str) -> None: ...
    def send(self, message: EmailMessage) -> None: ...
    def download(self, path: str) -> bytes: ...
    def messages(
        self, since: float
    ) -> Iterator[tuple[str | None, str | None, str | None, float, str, Callable[[], bytes]]]: ...
