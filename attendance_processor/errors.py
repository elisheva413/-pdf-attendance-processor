"""Compatibility exports for legacy ``errors`` imports.

This module keeps older import paths working:

    from errors import SomeError

The canonical location is ``domain.errors``.
"""

from domain.errors import *  # noqa: F403
