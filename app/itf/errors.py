from typing import final


@final
class CardError(Exception):
    """Card of an ITF field that is not YAML or does not fit the schema of such cards."""

    __slots__ = ()
