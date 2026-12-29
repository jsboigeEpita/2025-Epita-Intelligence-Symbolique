"""A meeting point that shows two phases ran together, without a clock."""

import asyncio
import threading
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
        self._arrived = 0
        self._arrived_met = asyncio.Event()
        self._gave_up = False

    def invoke(self, result: Any) -> Callable[[Any, Any], Awaitable[Any]]:
        async def _invoke(text: Any, ctx: Any) -> Any:
            self._started += 1
            if self._started >= self._parties:
                self._met.set()
            await asyncio.wait_for(self._met.wait(), timeout=self._timeout)
            return result

        return _invoke

    def invoke_arrive(self, result: Any) -> Callable[[Any, Any], Awaitable[Any]]:
        """An invoke that reaches the meeting before it answers.

        Unlike :meth:`invoke`, the party announces itself at the meeting:
        the witness is then :attr:`held`, and not the mere absence of a
        timeout.
        """

        async def _invoke(text: Any, ctx: Any) -> Any:
            await self.arrive()
            return result

        return _invoke

    async def arrive(self) -> None:
        """Count one arrival, and wait for the other parties.

        Unlike :meth:`invoke`, it carries no result and no signature: any
        fake can await it, wherever it sits in the call. The caller that
        arrives LAST is the one that opens the meeting; the others wait
        for it.
        """
        self._arrived += 1
        if self._arrived >= self._parties:
            self._arrived_met.set()
        try:
            await asyncio.wait_for(self._arrived_met.wait(), timeout=self._timeout)
        except asyncio.TimeoutError:
            # A party that gave up latches the meeting: it was not held, and
            # the sites that swallow a failed call would hide the fact.
            self._gave_up = True
            raise

    @property
    def held(self) -> bool:
        """The meeting was held, and no party ever gave up on it.

        A timeout latches the property to false — a meeting one party
        abandoned is not a meeting. The witness is this property, not the
        exception: the sites under test swallow a failed call, so only the
        meeting itself can say whether the calls flew together.
        """
        return self._arrived_met.is_set() and not self._gave_up


class ThreadRendezvous:
    """The same meeting, for parties that are threads.

    The executor gathers coroutines; a runner that fans out to a pool of
    threads cannot await an asyncio event. The witness is the same — the
    parties meet, or the meeting is not held — but the meeting is a
    :class:`threading.Barrier` and a party that gave up breaks it for the
    others too.
    """

    def __init__(self, parties: int, timeout: float = 10.0) -> None:
        self._parties = parties
        self._timeout = timeout
        self._barrier = threading.Barrier(parties, timeout=timeout)
        self._held = False
        self._gave_up = False

    def arrive(self) -> None:
        """Count one arrival, and wait for the other parties."""
        try:
            self._barrier.wait()
        except threading.BrokenBarrierError:
            # A party that gave up breaks the meeting for the others: it was
            # not held, and the sites under test swallow a failed call.
            self._gave_up = True
            raise
        self._held = True

    @property
    def held(self) -> bool:
        """The meeting was held, and no party ever gave up on it."""
        return self._held and not self._gave_up
