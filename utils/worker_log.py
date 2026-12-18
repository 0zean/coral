import logging
import time

from utils.memory import MemoryReadError

READ_FAILURE_LOG_INTERVAL = 30.0  # seconds between read-failure log lines from one worker


class WorkerLog:
    """How a worker loop reports what went wrong. Create one per loop.

    - read_failed: a MemoryReadError ended this tick or frame. Usually that is routine (the game freed an
      object between two reads), but a stale offset after a game update fails the same way, so it is
      logged, at most once every READ_FAILURE_LOG_INTERVAL seconds, rather than dropped.
    - bug: any other exception. Logged with its traceback once per exception type: the loop hits the
      same bug on every tick, and the first traceback is the useful one.
    """

    __slots__ = ("_bugs_seen", "_logger", "_name", "_next_read_log")

    def __init__(self, logger: logging.Logger, name: str) -> None:
        self._logger = logger
        self._name = name
        self._bugs_seen: set[type[BaseException]] = set()
        self._next_read_log = float("-inf")

    def read_failed(self, exc: MemoryReadError) -> None:
        now = time.monotonic()
        if now < self._next_read_log:
            return
        self._next_read_log = now + READ_FAILURE_LOG_INTERVAL
        self._logger.warning(
            "%s: %s. Routine if rare (an object was freed mid-read); if it keeps happening, the offsets may be "
            "stale or the game has exited.",
            self._name,
            exc,
        )

    def bug(self, exc: BaseException) -> None:
        if type(exc) in self._bugs_seen:
            return
        self._bugs_seen.add(type(exc))
        self._logger.warning("%s error", self._name, exc_info=exc)
