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

from typing import Any, Dict, List, Optional

from ccai.restclient.base.restapigroup import RestApiGroup

from ccai.restclient.proxmox.aspectsproxmox import (
    AspectsProxmox, DEFAULT_PROXMOX_ASPECTS
)
from ccai.errors.exceptions import SemanticError

from ccai.restclient.proxmox.apigroups.groupsupport import (
    compose_leaf, encode_multipart_form, extract_data_list, require_name,
    require_node_name, require_upload_filename
)
from ccai.restclient.proxmox.apigroups.qemugroup import (
    build_optional_task_handle
)
from ccai.restclient.proxmox.model.proxmoxstorage import ProxmoxStorage
from ccai.restclient.proxmox.model.proxmoxstoragevolume import (
    ProxmoxStorageVolume
)
from ccai.restclient.proxmox.model.proxmoxtaskhandle import ProxmoxTaskHandle


class StorageGroup(RestApiGroup):
    """
        :class:`StorageGroup` exposes the Proxmox VE node-storage endpoints —
        the ``/nodes/<node>/storage`` listing of storage pools, a storage's
        content listing, volume deletion, and ISO image upload.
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

    def list_storage_content(self, *, node_name: str, storage: str,
                             content: Optional[str] = None,
                             aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                             ) -> List[ProxmoxStorageVolume]:
        """
            List the volumes on a storage
            (``GET /nodes/<node>/storage/<storage>/content``).

            :param node_name: The node the storage lives on.
            :param storage: The storage pool name.
            :param content: Optional content-type filter sent as the
                ``content`` query parameter (``iso``, ``images``,
                ``vztmpl``, ``backup``, ``snippets`` ...); ``None`` lists
                every volume.
            :param aspects: Behaviour control for the call.

            :returns: A list of :class:`ProxmoxStorageVolume` records.

            :raises: :class:`SemanticError` when arguments are invalid; an
                ``Http*Error`` when Proxmox answers with a non-2xx status.
        """
        require_node_name(node_name=node_name)
        require_name(name="storage", value=storage)
        query: Optional[Dict[str, Any]] = None
        if content is not None:
            require_name(name="content", value=content)
            query = {"content": content}

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "storage", storage,
                                   "content"])
        response = client.request(method="GET", leaf=leaf, params=query,
                                  aspects=aspects)
        entries = extract_data_list(response=response,
                                    action="list storage content")

        rtnval: List[ProxmoxStorageVolume] = []
        for entry in entries:
            rtnval.append(ProxmoxStorageVolume.from_dict(entry))

        return rtnval

    def delete_volume(self, *, node_name: str, storage: str, volid: str,
                      aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                      ) -> Optional[ProxmoxTaskHandle]:
        """
            Delete a volume from a storage
            (``DELETE /nodes/<node>/storage/<storage>/content/<volid>``).

            The volume id is percent-encoded as one path segment (its ``:``
            and ``/`` included).  Every failure raises, including a volume
            that does not exist; list the content first when the volume may
            already be gone.

            :param node_name: The node the storage lives on.
            :param storage: The storage pool name.
            :param volid: The volume id (``<storage>:iso/<name>``, for
                example).
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the delete task, or
                ``None`` when Proxmox deleted the volume without a task.

            :raises: :class:`SemanticError` when arguments are invalid; an
                ``Http*Error`` when Proxmox answers with a non-2xx status;
                :class:`ProxmoxResponseError` when the answer is neither a
                UPID nor ``null``.
        """
        require_node_name(node_name=node_name)
        require_name(name="storage", value=storage)
        require_name(name="volid", value=volid)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "storage", storage,
                                   "content", volid])
        response = client.request(method="DELETE", leaf=leaf, aspects=aspects)
        rtnval = build_optional_task_handle(client=client, node_name=node_name,
                                            response=response,
                                            action="delete storage volume")
        return rtnval

    def upload_iso(self, *, node_name: str, storage: str, filename: str,
                   payload: bytes,
                   aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                   ) -> Optional[ProxmoxTaskHandle]:
        """
            Upload an ISO image to a storage as ``iso`` content
            (``POST /nodes/<node>/storage/<storage>/upload``, multipart
            ``content=iso`` plus the file in the ``filename`` field).

            The image becomes the volume ``<storage>:iso/<filename>``.  It
            is sent from memory; the payload never appears in a log line or
            error message (a cloud-init seed image can hold credentials).
            The upload is bounded by ``aspects.inactivity_timeout``.

            :param node_name: The node the storage lives on.
            :param storage: A storage that accepts ``iso`` content.
            :param filename: The file name to store the image under (a bare
                name; Proxmox expects an ``.iso`` or ``.img`` suffix).
            :param payload: The image bytes.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the import task that
                Proxmox starts after receiving the file, or ``None`` when
                the server finished within the call.  Wait on the handle
                before using the volume.

            :raises: :class:`SemanticError` when arguments are invalid; an
                ``Http*Error`` when Proxmox answers with a non-2xx status;
                :class:`ProxmoxResponseError` when the answer is neither a
                UPID nor ``null``.
        """
        require_node_name(node_name=node_name)
        require_name(name="storage", value=storage)
        require_upload_filename(filename=filename)
        if not isinstance(payload, (bytes, bytearray)):
            err_msg_lines = ["'payload' must be bytes."]
            err_msg_lines.append("FOUND: {}".format(type(payload).__name__))
            err_msg = os.linesep.join(err_msg_lines)
            raise SemanticError(err_msg)

        body, content_type = encode_multipart_form(fields={"content": "iso"},
                                                   file_field="filename",
                                                   filename=filename,
                                                   payload=payload)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "storage", storage,
                                   "upload"])
        response = client.request(method="POST", leaf=leaf, form_body=body,
                                  headers={"Content-Type": content_type},
                                  aspects=aspects)
        rtnval = build_optional_task_handle(client=client, node_name=node_name,
                                            response=response,
                                            action="upload iso")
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
