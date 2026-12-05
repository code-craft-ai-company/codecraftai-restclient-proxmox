"""
    .. module:: proxmoxresponseerror
        :platform: Darwin, Linux, Unix, Windows
        :synopsis: Module that contains the :class:`ProxmoxResponseError`
                   exception raised when a Proxmox VE response body cannot
                   be used.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


class ProxmoxResponseError(RuntimeError):
    """
        :class:`ProxmoxResponseError` is raised when a 2xx Proxmox VE
        response body is not the expected JSON ``{"data": ...}`` envelope,
        or an async call returns no UPID.  It is a remote run-time failure,
        not API misuse, so it derives from :class:`Exception`.
    """
