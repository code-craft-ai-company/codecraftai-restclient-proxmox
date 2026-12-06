"""
    .. module:: proxmoxstoragevolume
        :platform: Darwin, Linux, Unix, Windows
        :synopsis: Module that contains the :class:`ProxmoxStorageVolume`
                   model, a typed view over one entry of a storage's content
                   listing.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


from typing import Any, Dict, Optional


class ProxmoxStorageVolume:
    """
        :class:`ProxmoxStorageVolume` is a typed view over a single entry of
        the ``/nodes/<node>/storage/<storage>/content`` endpoint — an ISO
        image, container template, VM disk image, backup or snippet.
    """

    def __init__(self, *, volid: str, content: str,
                 volume_format: Optional[str] = None,
                 size: Optional[int] = None,
                 vmid: Optional[int] = None,
                 raw: Optional[Dict[str, Any]] = None) -> None:
        """
            Initialize a :class:`ProxmoxStorageVolume` instance.

            :param volid: The volume id (``<storage>:<type>/<name>`` or
                ``<storage>:<name>``).
            :param content: The content type (``iso``, ``images``,
                ``vztmpl``, ``backup``, ``snippets`` ...).
            :param volume_format: The volume format (``iso``, ``raw``,
                ``qcow2`` ...), or ``None``.
            :param size: The volume size in bytes, or ``None``.
            :param vmid: The owning guest id, or ``None`` for unowned
                volumes.
            :param raw: The raw response dictionary.

            :returns: ``None``.
        """
        self.volid = volid
        self.content = content
        self.volume_format = volume_format
        self.size = size
        self.vmid = vmid
        self.raw = raw if raw is not None else {}
        return

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProxmoxStorageVolume":
        """
            Construct a :class:`ProxmoxStorageVolume` from a response entry.

            :param data: The raw content entry dictionary.

            :returns: A populated :class:`ProxmoxStorageVolume`.
        """
        vmid_raw = data.get("vmid", None)
        vmid: Optional[int] = None
        if vmid_raw is not None:
            try:
                vmid = int(vmid_raw)
            except (TypeError, ValueError):
                vmid = None

        rtnval = cls(volid=str(data.get("volid", "")),
                     content=str(data.get("content", "")),
                     volume_format=data.get("format", None),
                     size=data.get("size", None),
                     vmid=vmid,
                     raw=dict(data))
        return rtnval
