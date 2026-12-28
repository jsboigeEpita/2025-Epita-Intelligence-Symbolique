"""A meeting point that shows two phases ran together, without a clock."""

import asyncio
from typing import Any, Awaitable, Callable


class Rendezvous:
    """Every phase waits until ``parties`` of them have started.

    Started together, they all return at once. Started one after the other,
    the first one waits for a phase that cannot come and fails. The result
    does not depend on the speed of the machine: ``timeout`` is only spent
    when the phases are not concurrent.
    """

    def __init__(self, parties: int, timeout: float = 10.0) -> None:
        self._parties = parties
        self._timeout = timeout
        self._started = 0
        self._met = asyncio.Event()

    def invoke(self, result: Any) -> Callable[[Any, Any], Awaitable[Any]]:
        async def _invoke(text: Any, ctx: Any) -> Any:
            self._started += 1
            if self._started >= self._parties:
                self._met.set()
            await asyncio.wait_for(self._met.wait(), timeout=self._timeout)
            return result

        return _invoke
