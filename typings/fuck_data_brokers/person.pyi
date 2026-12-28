from typing import Any

def for_broker(profile: dict[str, Any], broker: dict[str, Any]) -> dict[str, Any]: ...
def lookup_emails(profile: dict[str, Any]) -> list[str]: ...
def need_profile(state: dict[str, Any]) -> dict[str, Any]: ...
def own_emails(profile: dict[str, Any]) -> list[str]: ...
def more(state: dict[str, Any]) -> list[str]: ...

DROP_TIP: str

def set_profile(
    state: dict[str, Any],
    name: str,
    email: str,
    city: str,
    region: str,
    country: str,
    place: str,
    email2: str = "",
    reply_only: bool = False,
    alias_domain: str = "",
) -> dict[str, Any]: ...
