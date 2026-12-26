"""Shared error type."""

from contextlib import contextmanager


class AppError(Exception):
    """A problem whose message is clear and safe to show to the user."""


@contextmanager
def explain_damage(message):
    """Turn any failure while reading a file into one clear message.

    The Word and PDF libraries fail in dozens of ways on damaged files, with
    error types of their own, so listing them one by one would miss some.
    """
    try:
        yield
    except AppError:
        raise
    except Exception:
        raise AppError(message) from None
