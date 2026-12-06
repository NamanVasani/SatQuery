"""Request-scoped raster processing counts and process peak memory."""

from contextvars import ContextVar
import resource
import sys

processing_calls = ContextVar("processing_calls", default=None)


def count_processing_call():
    """Count one raster processing call for the current request."""
    counts = processing_calls.get()
    if counts is not None:
        counts["raster"] += 1


def count_auth_retry():
    """Count one auth retry for the current request."""
    counts = processing_calls.get()
    if counts is not None:
        counts["auth_retries"] = counts.get("auth_retries", 0) + 1


def peak_rss_mib():
    """Peak memory use of this process in MiB."""
    divisor = 1024**2 if sys.platform == "darwin" else 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / divisor
