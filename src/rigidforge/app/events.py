"""Plain-Python change notification, in place of Qt signals.

An ``Event`` holds callbacks and calls them, in the order they connected, on ``emit``.
Everything runs on the caller's thread; a front end that needs its own event loop (the Qt
GUI's signals, a web server's async loop) connects an adapter.
"""

from collections.abc import Callable


class Event[*Ts]:
    def __init__(self) -> None:
        self._listeners: list[Callable[[*Ts], object]] = []

    def connect(self, listener: Callable[[*Ts], object]) -> None:
        self._listeners.append(listener)

    def disconnect(self, listener: Callable[[*Ts], object]) -> None:
        """Remove one connection of ``listener`` (no error if it is not connected)."""
        if listener in self._listeners:
            self._listeners.remove(listener)

    def emit(self, *args: *Ts) -> None:
        for listener in list(self._listeners):
            listener(*args)
