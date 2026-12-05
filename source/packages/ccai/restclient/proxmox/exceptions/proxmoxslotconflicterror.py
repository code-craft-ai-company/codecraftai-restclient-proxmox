"""
    .. module:: proxmoxslotconflicterror
        :platform: Darwin, Linux, Unix, Windows
        :synopsis: Module that contains the :class:`ProxmoxSlotConflictError`
                   exception raised when a VM config slot already holds a
                   different device.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


class ProxmoxSlotConflictError(RuntimeError):
    """
        :class:`ProxmoxSlotConflictError` is raised when an attach targets a
        VM config slot that already holds a device that differs from the
        requested one.  The client never overwrites an occupied slot: the
        existing volume would be detached and a new one allocated.
    """
