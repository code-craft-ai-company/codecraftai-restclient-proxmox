"""
    .. module:: storagegroup
        :platform: Darwin, Linux, Unix, Windows
        :synopsis: Module that contains the :class:`StorageGroup` api group
                   exposing the Proxmox VE node-storage endpoints.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


import os

from typing import List

from ccai.restclient.base.restapigroup import RestApiGroup

from ccai.restclient.proxmox.aspectsproxmox import (
    AspectsProxmox, DEFAULT_PROXMOX_ASPECTS
)
from ccai.errors.exceptions import SemanticError

from ccai.restclient.proxmox.apigroups.groupsupport import (
    compose_leaf, extract_data_list, require_node_name
)
from ccai.restclient.proxmox.model.proxmoxstorage import ProxmoxStorage


class StorageGroup(RestApiGroup):
    """
        :class:`StorageGroup` exposes the Proxmox VE node-storage endpoint —
        the ``/nodes/<node>/storage`` listing of storage pools.
    """

    def list_node_storages(self, *, node_name: str,
                           aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                           ) -> List[ProxmoxStorage]:
        """
            List every storage pool visible to a node.

            :param node_name: The node to query.
            :param aspects: Behaviour control for the call.

            :returns: A list of :class:`ProxmoxStorage` records.

            :raises: :class:`SemanticError` when ``node_name`` is empty.
        """
        require_node_name(node_name=node_name)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "storage"])
        response = client.request(method="GET", leaf=leaf, aspects=aspects)
        entries = extract_data_list(response=response,
                                    action="list node storages")

        rtnval: List[ProxmoxStorage] = []
        for entry in entries:
            rtnval.append(ProxmoxStorage.from_dict(entry))

        return rtnval

    def has_snippet(self, *, node_name: str, storage: str, filename: str,
                    aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                    ) -> bool:
        """
            Return whether a snippet file already exists on a storage.

            :param node_name: The node the storage lives on.
            :param storage: The storage pool name.
            :param filename: The snippet filename to look for.
            :param aspects: Behaviour control for the call.

            :returns: ``True`` when a snippet with that filename exists.

            :raises: :class:`SemanticError` when arguments are invalid.
        """
        require_node_name(node_name=node_name)
        if storage is None or len(storage) == 0:
            raise SemanticError("'storage' must be a non-empty string.")
        if filename is None or len(filename) == 0:
            raise SemanticError("'filename' must be a non-empty string.")

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "storage", storage,
                                   "content"])
        response = client.request(method="GET", leaf=leaf, aspects=aspects)
        entries = extract_data_list(response=response,
                                    action="list storage content")

        wanted = "{}:snippets/{}".format(storage, filename)
        rtnval = False
        for entry in entries:
            volid = entry.get("volid", "")
            if volid == wanted or volid.endswith("/" + filename):
                rtnval = True
                break

        return rtnval

    def upload_snippet(self, *, node_name: str, storage: str, filename: str,
                       content: str,
                       aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                       ) -> str:
        """
            Upload a cloud-init snippet file to a Proxmox storage.

            NOT SUPPORTED: this always raises without contacting Proxmox.
            The Proxmox VE upload endpoint
            (``POST /nodes/<node>/storage/<storage>/upload``) accepts only
            ``iso``, ``vztmpl`` and ``import`` content as a multipart file
            upload, and no other API endpoint writes a snippets file.  The
            request this method used to send was always rejected.

            :param node_name: The node the storage lives on.
            :param storage: The storage pool name.
            :param filename: The snippet filename to write.
            :param content: The snippet body.
            :param aspects: Behaviour control for the call.

            :returns: Never returns.

            :raises: :class:`NotImplementedError` always.
        """
        err_msg_lines = ["ProxmoxClient.storage.upload_snippet is not "
                         "supported."]
        err_msg_lines.append("REASON: the Proxmox VE API cannot write snippet "
                             "files; storage upload accepts only iso, vztmpl "
                             "and import content.")
        err_msg_lines.append("NODE: {}".format(node_name))
        err_msg_lines.append("STORAGE: {}".format(storage))
        err_msg_lines.append("FILENAME: {}".format(filename))
        err_msg = os.linesep.join(err_msg_lines)
        raise NotImplementedError(err_msg)
