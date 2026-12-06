"""
    .. module:: groupsupport
        :platform: Darwin, Linux, Unix, Windows
        :synopsis: Module that contains shared helpers used by the Proxmox VE
                   api-group classes — nested-URL composition and response
                   handling.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


import os
import re
import uuid

from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from requests import Response

from ccai.errors.exceptions import HttpOtherCodeError, SemanticError
from ccai.errors.raising import raise_for_http_status

from ccai.restclient.proxmox.exceptions.proxmoxresponseerror import (
    ProxmoxResponseError
)


API_BASE = "/api2/json"


def compose_leaf(*, parts: List[str], safe: str = "") -> str:
    """
        Compose a Proxmox VE API leaf path by percent-encoding each path
        segment independently and joining them under the ``/api2/json``
        prefix.

        :param parts: Ordered list of path segments.  Each segment is
            required to be a non-empty string; ``None`` or empty segments
            are rejected.
        :param safe: Additional characters that must not be percent-encoded
            within a segment.  Proxmox UPID segments contain ``:`` and
            ``@`` which are valid path characters and must be preserved so
            the server-side route matches.

        :returns: The composed leaf path beginning with ``/api2/json/``.

        :raises: :class:`SemanticError` when a segment is ``None`` or empty.
    """
    if parts is None:
        raise SemanticError("compose_leaf requires a non-None 'parts' list.")
    if len(parts) == 0:
        raise SemanticError("compose_leaf requires at least one path segment.")

    encoded_segments: List[str] = []
    for part in parts:
        if part is None:
            err_msg_lines = ["compose_leaf path segment must not be None."]
            err_msg_lines.append("PARTS: {!r}".format(parts))
            err_msg = os.linesep.join(err_msg_lines)
            raise SemanticError(err_msg)
        if not isinstance(part, str):
            err_msg_lines = ["compose_leaf path segments must be strings."]
            err_msg_lines.append("SEGMENT: {!r}".format(part))
            err_msg = os.linesep.join(err_msg_lines)
            raise SemanticError(err_msg)
        if len(part) == 0:
            err_msg_lines = ["compose_leaf path segment must not be empty."]
            err_msg_lines.append("PARTS: {!r}".format(parts))
            err_msg = os.linesep.join(err_msg_lines)
            raise SemanticError(err_msg)

        encoded = quote(part, safe=safe)
        encoded_segments.append(encoded)

    joined = "/".join(encoded_segments)
    rtnval = "{}/{}".format(API_BASE, joined)
    return rtnval


def require_node_name(*, node_name: str) -> None:
    """
        Validate a node-name argument.

        :param node_name: The node name to check.

        :returns: ``None``.

        :raises: :class:`SemanticError` when ``node_name`` is empty.
    """
    if node_name is None or len(node_name) == 0:
        raise SemanticError("'node_name' must be a non-empty string.")
    return


def require_vmid(*, vmid: int) -> None:
    """
        Validate a VM/container identifier argument.

        :param vmid: The numeric identifier to check.

        :returns: ``None``.

        :raises: :class:`SemanticError` when ``vmid`` is not a positive int.
    """
    if vmid is None:
        raise SemanticError("'vmid' must be a positive integer.")
    if not isinstance(vmid, int):
        raise SemanticError("'vmid' must be a positive integer.")
    if vmid <= 0:
        raise SemanticError("'vmid' must be a positive integer.")
    return


def require_name(*, name: str, value: str) -> None:
    """
        Validate a required string argument (a storage name, a volume id).

        :param name: The argument name, used in the error message.
        :param value: The value to check.

        :returns: ``None``.

        :raises: :class:`SemanticError` when ``value`` is not a non-empty
            string.
    """
    if not isinstance(value, str) or len(value) == 0:
        err_msg = "'{}' must be a non-empty string.".format(name)
        raise SemanticError(err_msg)
    return


def require_form_body(*, name: str, value: Dict[str, Any]) -> None:
    """
        Validate a dictionary of form fields sent as a write-call body.

        The error names the argument and the offending key only: form
        values can carry secrets (``cipassword`` in a VM config, for
        example) and never appear in the message.

        :param name: The argument name, used in the error message.
        :param value: The form fields to check.

        :returns: ``None``.

        :raises: :class:`SemanticError` when ``value`` is not a non-empty
            dict with non-empty string keys.
    """
    if not isinstance(value, dict) or len(value) == 0:
        err_msg = "'{}' must be a non-empty dict of form fields.".format(name)
        raise SemanticError(err_msg)
    for key in value.keys():
        if not isinstance(key, str) or len(key) == 0:
            err_msg_lines = ["'{}' keys must be non-empty strings.".format(
                name
            )]
            err_msg_lines.append("KEY: {!r}".format(key))
            err_msg = os.linesep.join(err_msg_lines)
            raise SemanticError(err_msg)
    return


# Characters that cannot appear in an uploaded file name: path separators,
# the multipart header quote, and line breaks / NUL that would end the
# Content-Disposition header.
_UPLOAD_FILENAME_FORBIDDEN = ("/", "\\", "\"", "\r", "\n", "\x00")


def require_upload_filename(*, filename: str) -> None:
    """
        Validate the file name of a storage upload.

        :param filename: The file name the volume is stored under.

        :returns: ``None``.

        :raises: :class:`SemanticError` when ``filename`` is empty, is
            ``.`` or ``..``, or contains a path separator, a double quote,
            a line break or NUL.
    """
    require_name(name="filename", value=filename)
    if filename in (".", ".."):
        raise SemanticError("'filename' must name a file, not '.' or '..'.")
    for forbidden in _UPLOAD_FILENAME_FORBIDDEN:
        if forbidden in filename:
            err_msg_lines = ["'filename' must be a bare file name."]
            err_msg_lines.append("FILENAME: {!r}".format(filename))
            err_msg_lines.append("FORBIDDEN: {!r}".format(forbidden))
            err_msg = os.linesep.join(err_msg_lines)
            raise SemanticError(err_msg)
    return


def encode_multipart_form(*, fields: Dict[str, str], file_field: str,
                          filename: str, payload: bytes) -> Tuple[bytes, str]:
    """
        Build a ``multipart/form-data`` request body carrying plain fields
        and one file.

        The boundary is random and is re-drawn in the (practically
        impossible) case that it occurs in the payload.  ``filename`` must
        already have passed :func:`require_upload_filename`.

        :param fields: Plain form fields (name to value).
        :param file_field: The form-field name of the file part.
        :param filename: The file name sent in the file part.
        :param payload: The file content.

        :returns: ``(body, content_type)`` where ``content_type`` carries
            the boundary.
    """
    boundary = "ccai-{}".format(uuid.uuid4().hex)
    while boundary.encode("ascii") in payload:
        boundary = "ccai-{}".format(uuid.uuid4().hex)

    parts: List[bytes] = []
    for field_name, field_value in fields.items():
        field_part = ("--{}\r\nContent-Disposition: form-data; "
                      "name=\"{}\"\r\n\r\n{}\r\n").format(boundary, field_name,
                                                          field_value)
        parts.append(field_part.encode("utf-8"))

    file_header = ("--{}\r\nContent-Disposition: form-data; name=\"{}\"; "
                   "filename=\"{}\"\r\nContent-Type: application/octet-stream"
                   "\r\n\r\n").format(boundary, file_field, filename)
    parts.append(file_header.encode("utf-8"))
    parts.append(bytes(payload))
    parts.append("\r\n--{}--\r\n".format(boundary).encode("ascii"))

    body = b"".join(parts)
    content_type = "multipart/form-data; boundary={}".format(boundary)
    rtnval = (body, content_type)
    return rtnval


def raise_for_status(*, response: Response, action: str) -> None:
    """
        Raise the standard ``ccai.errors`` HTTP error for a non-2xx response.

        A non-2xx answer is a remote run-time failure (VM locked, storage
        full, node offline ...), not API misuse, so it is raised as the
        same :class:`http.client.HTTPException` family the sibling REST
        clients use (for example :class:`HttpInternalServerError` for a
        500), via :func:`ccai.errors.raising.raise_for_http_status`.

        :param response: The :class:`Response` to inspect.
        :param action: A short description of the attempted action.

        :returns: ``None``.

        :raises: An ``Http*Error`` from :mod:`ccai.errors.exceptions` when
            the status is not 2xx.
    """
    status = response.status_code
    if 200 <= status < 300:
        return

    context = "Proxmox VE API call failed: {}.".format(action)
    raise_for_http_status(status, response.text, response.url,
                          context=context)

    # raise_for_http_status only raises for >= 300; a non-2xx status below
    # 200 is still a failure of this call.
    err_msg_lines = [context]
    err_msg_lines.append("STATUS: {}".format(status))
    err_msg_lines.append("URL: {}".format(response.url))
    err_msg = os.linesep.join(err_msg_lines)
    raise HttpOtherCodeError(err_msg)


def extract_data(*, response: Response, action: str) -> Any:
    """
        Extract the ``data`` member from a Proxmox VE JSON response.

        Proxmox wraps every payload in a ``{"data": ...}`` envelope.  This
        helper validates the response status and returns the unwrapped
        value.

        :param response: The :class:`Response` to parse.
        :param action: A short description of the attempted action.

        :returns: The unwrapped ``data`` value (dict, list, scalar, or
            ``None``).

        :raises: An ``Http*Error`` when the response is not 2xx (see
            :func:`raise_for_status`); :class:`ProxmoxResponseError` when the
            body is not a JSON object.
    """
    raise_for_status(response=response, action=action)

    try:
        payload = response.json()
    except ValueError:
        err_msg_lines = ["Proxmox VE response was not valid JSON: {}.".format(
            action
        )]
        err_msg_lines.append("RESPONSE:")
        err_msg_lines.append(response.text)
        err_msg = os.linesep.join(err_msg_lines)
        raise ProxmoxResponseError(err_msg) from None

    if not isinstance(payload, dict):
        err_msg_lines = ["Proxmox VE response envelope was not an object."]
        err_msg_lines.append("ACTION: {}".format(action))
        err_msg = os.linesep.join(err_msg_lines)
        raise ProxmoxResponseError(err_msg)

    rtnval = payload.get("data", None)
    return rtnval


def extract_data_list(*, response: Response, action: str) -> List[Dict[str, Any]]:
    """
        Extract the ``data`` member from a Proxmox VE response and coerce it
        into a list of dictionaries.

        :param response: The :class:`Response` to parse.
        :param action: A short description of the attempted action.

        :returns: A list of dictionaries (empty when ``data`` is ``None``).
    """
    data = extract_data(response=response, action=action)

    rtnval: List[Dict[str, Any]] = []
    if data is None:
        return rtnval
    if isinstance(data, list):
        for entry in data:
            if isinstance(entry, dict):
                rtnval.append(entry)
        return rtnval

    return rtnval


def upid_node_name(*, upid: str) -> Optional[str]:
    """
        Return the node name carried by a Proxmox UPID.

        A UPID has the form ``UPID:<node>:<pid>:<pstart>:<starttime>:<type>:
        <id>:<user>:``; the task log, and so the task-status endpoint, lives
        on ``<node>``.

        :param upid: The UPID string.

        :returns: The node name, or ``None`` when ``upid`` is not a
            parseable UPID.
    """
    rtnval: Optional[str] = None
    if isinstance(upid, str):
        fields = upid.split(":")
        if len(fields) >= 3 and fields[0] == "UPID" and len(fields[1]) > 0:
            rtnval = fields[1]
    return rtnval


def is_missing_guest_config(*, response: Response, config_dir: str,
                            vmid: int) -> bool:
    """
        Report whether a failed DELETE says that the guest itself does not
        exist.

        Proxmox VE answers a DELETE of an unknown guest with HTTP 500 and
        ``Configuration file 'nodes/<node>/<config_dir>/<vmid>.conf' does not
        exist``.  Other "does not exist" failures (a storage referenced by
        the guest, for example) are real failures and do not match.

        :param response: The DELETE :class:`Response`.
        :param config_dir: ``qemu-server`` for VMs, ``lxc`` for containers.
        :param vmid: The guest identifier.

        :returns: ``True`` when the response reports the guest config as
            missing.
    """
    pattern = r"Configuration file '[^']*/{}/{}\.conf' does not exist".format(
        re.escape(config_dir), int(vmid)
    )
    rtnval = False
    if response.status_code == 500:
        if re.search(pattern, response.text) is not None:
            rtnval = True
    return rtnval
