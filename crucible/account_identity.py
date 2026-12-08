"""Presentation for irreversible account tombstones, never reusable identities."""
DELETED_PREFIX = '~deleted~'
DELETED_LABEL = 'Deleted account'


def deleted_handle(handle):
    return isinstance(handle, str) and handle.startswith(DELETED_PREFIX)


def display_handle(handle):
    return DELETED_LABEL if deleted_handle(handle) else handle
