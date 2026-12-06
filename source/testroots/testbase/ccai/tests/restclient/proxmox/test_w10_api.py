"""
    .. module:: test_w10_api
        :platform: Darwin, Linux, Unix, Windows
        :synopsis: Tests for the W10 public API that replaces the raw
                   ``ProxmoxClient.request`` calls of the provisioning
                   Proxmox venue: VM firewall options, ISO upload, storage
                   content list/delete, and VM config get/set.  HTTP is
                   intercepted with requests_mock; no Proxmox node is
                   contacted, except by the live test, which is skipped
                   unless ``RUN_LIVE_PROXMOX=1``.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


import os

from email import policy
from email.parser import BytesParser
from typing import Dict, Tuple
from urllib.parse import parse_qs

import requests_mock

from ccai.credentials.proxmoxapitokencredential import (
    ProxmoxApiTokenCredential
)
from ccai.errors.exceptions import (
    HttpInternalServerError, SemanticError, SkipError
)

from ccai.restclient.proxmox.aspectsproxmox import AspectsProxmox
from ccai.restclient.proxmox.exceptions.proxmoxresponseerror import (
    ProxmoxResponseError
)
from ccai.restclient.proxmox.proxmoxclient import ProxmoxClient


HOST = "pve.example.test"
BASE = "https://pve.example.test:8006/api2/json"
CONFIG_URL = "{}/nodes/pve/qemu/100/config".format(BASE)
OPTIONS_URL = "{}/nodes/pve/qemu/100/firewall/options".format(BASE)
UPLOAD_URL = "{}/nodes/pve/storage/local/upload".format(BASE)
CONTENT_URL = "{}/nodes/pve/storage/local/content".format(BASE)
UPLOAD_UPID = "UPID:pve2:0000A1B2:0001C3D4:65000000:imgcopy::root@pam:"
DELETE_UPID = "UPID:pve:0000A1B3:0001C3D5:65000001:imgdel:local:root@pam:"
SECRET_MARKER = "s3cr3t-do-not-log"


def _credential() -> ProxmoxApiTokenCredential:
    """
        Build a deterministic API-token credential.

        :returns: A :class:`ProxmoxApiTokenCredential`.
    """
    rtnval = ProxmoxApiTokenCredential(
        identifier="proxmox-test", categories=["vm-venue"],
        token_id="root@pam!automation",
        secret="00000000-0000-0000-0000-000000000000",
    )
    return rtnval


def _aspects() -> AspectsProxmox:
    """
        Build aspects tuned for fast test polling.

        :returns: An :class:`AspectsProxmox`.
    """
    rtnval = AspectsProxmox(completion_timeout=5.0,
                            task_poll_interval_seconds=0.001)
    return rtnval


def _client() -> ProxmoxClient:
    """
        Build a :class:`ProxmoxClient` bound to the test host.

        :returns: A :class:`ProxmoxClient`.
    """
    rtnval = ProxmoxClient(credential=_credential(), host=HOST,
                           aspects=_aspects())
    return rtnval


def _form(request) -> Dict[str, str]:
    """
        Decode a recorded form-encoded request body.

        :param request: A requests_mock request record.

        :returns: The decoded form as ``{key: value}``.
    """
    decoded = parse_qs(request.text or "")
    rtnval = {key: values[0] for key, values in decoded.items()}
    return rtnval


def _multipart(request) -> Dict[str, Tuple[str, bytes]]:
    """
        Decode a recorded ``multipart/form-data`` request body.

        :param request: A requests_mock request record.

        :returns: ``{field name: (file name or "", content bytes)}``.
    """
    content_type = request.headers["Content-Type"]
    raw = b"Content-Type: " + content_type.encode("ascii") + b"\r\n\r\n"
    raw = raw + request.body
    message = BytesParser(policy=policy.default).parsebytes(raw)

    rtnval: Dict[str, Tuple[str, bytes]] = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        filename = part.get_filename() or ""
        rtnval[name] = (filename, part.get_payload(decode=True))
    return rtnval


# ----------------------------------------------------------------------
# VM firewall options
# ----------------------------------------------------------------------

def test_get_vm_firewall_options_returns_data() -> None:
    """
        ``get_vm_firewall_options`` GETs the options endpoint and returns
        the ``data`` object.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get(OPTIONS_URL, json={"data": {"enable": 1,
                                             "policy_in": "DROP"}})
        options = client.firewall.get_vm_firewall_options(
            node_name="pve", vmid=100, aspects=_aspects())

    assert options == {"enable": 1, "policy_in": "DROP"}
    return


def test_set_vm_firewall_options_puts_form() -> None:
    """
        ``set_vm_firewall_options`` PUTs the options form-encoded.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        matcher = mock.put(OPTIONS_URL, json={"data": None})
        result = client.firewall.set_vm_firewall_options(
            node_name="pve", vmid=100,
            options={"enable": 1, "policy_in": "DROP",
                     "policy_out": "ACCEPT"},
            aspects=_aspects())
        history = list(mock.request_history)

    assert result is None
    assert [req.method for req in history] == ["PUT"]
    assert _form(matcher.last_request) == {"enable": "1", "policy_in": "DROP",
                                           "policy_out": "ACCEPT"}
    return


def test_set_vm_firewall_options_rejects_empty_without_request() -> None:
    """
        An empty options dict is API misuse: SemanticError, nothing sent.

        :returns: ``None``.
    """
    client = _client()
    raised = False
    with requests_mock.Mocker() as mock:
        try:
            client.firewall.set_vm_firewall_options(
                node_name="pve", vmid=100, options={}, aspects=_aspects())
        except SemanticError:
            raised = True
        history = list(mock.request_history)

    assert raised is True
    assert len(history) == 0
    return


def test_set_vm_firewall_options_remote_failure_raises_http_error() -> None:
    """
        A 500 from the options endpoint raises the standard HTTP error.

        :returns: ``None``.
    """
    client = _client()
    raised = None
    with requests_mock.Mocker() as mock:
        mock.put(OPTIONS_URL, status_code=500, text="firewall config locked")
        try:
            client.firewall.set_vm_firewall_options(
                node_name="pve", vmid=100, options={"enable": 1},
                aspects=_aspects())
        except HttpInternalServerError as err:
            raised = err

    assert raised is not None
    assert "set vm firewall options" in str(raised)
    return


# ----------------------------------------------------------------------
# ISO upload
# ----------------------------------------------------------------------

def test_upload_iso_sends_multipart_and_follows_upid() -> None:
    """
        ``upload_iso`` POSTs ``content=iso`` and the file in the
        ``filename`` field, and returns a handle that polls the node named
        in the UPID.

        :returns: ``None``.
    """
    client = _client()
    payload = b"\x00CD001\r\n--not-a-boundary\r\n" + bytes(range(256))
    status_url = "{}/nodes/pve2/tasks/{}/status".format(BASE, UPLOAD_UPID)
    with requests_mock.Mocker() as mock:
        matcher = mock.post(UPLOAD_URL, json={"data": UPLOAD_UPID})
        mock.get(status_url,
                 json={"data": {"status": "stopped", "exitstatus": "OK"}})
        handle = client.storage.upload_iso(node_name="pve", storage="local",
                                           filename="seed-vm1.iso",
                                           payload=payload,
                                           aspects=_aspects())
        status = handle.wait(aspects=_aspects())
        request = matcher.last_request

    assert handle.upid == UPLOAD_UPID
    assert handle.node_name == "pve2"
    assert status.is_successful is True
    assert request.headers["Content-Type"].startswith(
        "multipart/form-data; boundary=")
    parts = _multipart(request)
    assert parts["content"] == ("", b"iso")
    assert parts["filename"] == ("seed-vm1.iso", payload)
    return


def test_upload_iso_null_data_returns_none() -> None:
    """
        A ``data: null`` answer (finished within the call) returns ``None``.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.post(UPLOAD_URL, json={"data": None})
        handle = client.storage.upload_iso(node_name="pve", storage="local",
                                           filename="seed.iso",
                                           payload=b"iso-bytes",
                                           aspects=_aspects())

    assert handle is None
    return


def test_upload_iso_non_upid_answer_raises_response_error() -> None:
    """
        An answer that is neither ``null`` nor a UPID string raises
        :class:`ProxmoxResponseError`.

        :returns: ``None``.
    """
    client = _client()
    raised = False
    with requests_mock.Mocker() as mock:
        mock.post(UPLOAD_URL, json={"data": {"unexpected": True}})
        try:
            client.storage.upload_iso(node_name="pve", storage="local",
                                      filename="seed.iso", payload=b"x",
                                      aspects=_aspects())
        except ProxmoxResponseError:
            raised = True

    assert raised is True
    return


def test_upload_iso_failure_does_not_expose_payload() -> None:
    """
        A failed upload raises the HTTP error without the file content in
        its message.

        :returns: ``None``.
    """
    client = _client()
    payload = "password: {}".format(SECRET_MARKER).encode("utf-8")
    raised = None
    with requests_mock.Mocker() as mock:
        mock.post(UPLOAD_URL, status_code=500, text="storage full")
        try:
            client.storage.upload_iso(node_name="pve", storage="local",
                                      filename="seed.iso", payload=payload,
                                      aspects=_aspects())
        except HttpInternalServerError as err:
            raised = err

    assert raised is not None
    assert SECRET_MARKER not in str(raised)
    assert SECRET_MARKER not in repr(raised)
    return


def test_upload_iso_rejects_bad_filenames_without_request() -> None:
    """
        Empty names, ``..``, path separators, quotes and line breaks are
        refused with SemanticError before anything is sent.

        :returns: ``None``.
    """
    client = _client()
    bad_names = ["", "..", "../seed.iso", "dir\\seed.iso", "se\"ed.iso",
                 "seed\r\n.iso"]
    refused = []
    with requests_mock.Mocker() as mock:
        for name in bad_names:
            try:
                client.storage.upload_iso(node_name="pve", storage="local",
                                          filename=name, payload=b"x",
                                          aspects=_aspects())
            except SemanticError:
                refused.append(name)
        history = list(mock.request_history)

    assert refused == bad_names
    assert len(history) == 0
    return


def test_upload_iso_rejects_text_payload() -> None:
    """
        A ``str`` payload is API misuse: SemanticError, nothing sent.

        :returns: ``None``.
    """
    client = _client()
    raised = False
    with requests_mock.Mocker() as mock:
        try:
            client.storage.upload_iso(node_name="pve", storage="local",
                                      filename="seed.iso", payload="text",
                                      aspects=_aspects())
        except SemanticError:
            raised = True
        history = list(mock.request_history)

    assert raised is True
    assert len(history) == 0
    return


# ----------------------------------------------------------------------
# Storage content list / delete
# ----------------------------------------------------------------------

def test_list_storage_content_with_filter() -> None:
    """
        The content filter is sent as the ``content`` query parameter and
        the entries come back as typed volumes.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        matcher = mock.get(CONTENT_URL, json={"data": [
            {"volid": "local:iso/seed.iso", "content": "iso",
             "format": "iso", "size": 1024},
            {"volid": "local:iso/other.iso", "content": "iso",
             "format": "iso", "size": 2048, "vmid": "101"},
        ]})
        volumes = client.storage.list_storage_content(node_name="pve",
                                                      storage="local",
                                                      content="iso",
                                                      aspects=_aspects())
        request = matcher.last_request

    assert request.qs == {"content": ["iso"]}
    assert [vol.volid for vol in volumes] == ["local:iso/seed.iso",
                                             "local:iso/other.iso"]
    assert volumes[0].content == "iso"
    assert volumes[0].volume_format == "iso"
    assert volumes[0].size == 1024
    assert volumes[0].vmid is None
    assert volumes[1].vmid == 101
    return


def test_list_storage_content_without_filter_sends_no_query() -> None:
    """
        Without a filter no query string is sent.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        matcher = mock.get(CONTENT_URL, json={"data": []})
        volumes = client.storage.list_storage_content(node_name="pve",
                                                      storage="local",
                                                      aspects=_aspects())
        request = matcher.last_request

    assert volumes == []
    assert request.query == ""
    return


def test_delete_volume_encodes_volid_and_follows_upid() -> None:
    """
        The volume id is percent-encoded as one path segment and the
        returned UPID becomes a task handle.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.delete(requests_mock.ANY, json={"data": DELETE_UPID})
        handle = client.storage.delete_volume(node_name="pve",
                                              storage="local",
                                              volid="local:iso/seed vm.iso",
                                              aspects=_aspects())
        request = mock.request_history[0]

    expected = "{}/nodes/pve/storage/local/content/{}".format(
        BASE, "local%3Aiso%2Fseed%20vm.iso")
    assert request.method == "DELETE"
    assert request.url == expected, request.url
    assert handle is not None
    assert handle.upid == DELETE_UPID
    return


def test_delete_volume_null_data_returns_none() -> None:
    """
        A ``data: null`` answer returns ``None``.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.delete(requests_mock.ANY, json={"data": None})
        handle = client.storage.delete_volume(node_name="pve",
                                              storage="local",
                                              volid="local:iso/seed.iso",
                                              aspects=_aspects())

    assert handle is None
    return


def test_delete_volume_missing_volume_raises() -> None:
    """
        Every failure raises; a missing volume is not silently ignored.

        :returns: ``None``.
    """
    client = _client()
    raised = False
    with requests_mock.Mocker() as mock:
        mock.delete(requests_mock.ANY, status_code=500,
                    text="volume 'local:iso/seed.iso' does not exist")
        try:
            client.storage.delete_volume(node_name="pve", storage="local",
                                         volid="local:iso/seed.iso",
                                         aspects=_aspects())
        except HttpInternalServerError:
            raised = True

    assert raised is True
    return


# ----------------------------------------------------------------------
# VM config get / set
# ----------------------------------------------------------------------

def test_get_vm_config_returns_data() -> None:
    """
        ``get_vm_config`` returns the config object unparsed.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get(CONFIG_URL, json={"data": {
            "net0": "virtio=BC:24:11:00:00:01,bridge=vmbr0", "cores": 2}})
        config = client.qemu.get_vm_config(node_name="pve", vmid=100,
                                           aspects=_aspects())

    assert config == {"net0": "virtio=BC:24:11:00:00:01,bridge=vmbr0",
                      "cores": 2}
    return


def test_update_vm_config_puts_form() -> None:
    """
        ``update_vm_config`` PUTs the changes form-encoded.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        matcher = mock.put(CONFIG_URL, json={"data": None})
        result = client.qemu.update_vm_config(
            node_name="pve", vmid=100,
            changes={"ide2": "local:iso/seed.iso,media=cdrom",
                     "delete": "ide3"},
            aspects=_aspects())

    assert result is None
    assert _form(matcher.last_request) == {
        "ide2": "local:iso/seed.iso,media=cdrom", "delete": "ide3"}
    return


def test_update_vm_config_failure_does_not_expose_values() -> None:
    """
        A failed config update raises the HTTP error without the submitted
        values in its message.

        :returns: ``None``.
    """
    client = _client()
    raised = None
    with requests_mock.Mocker() as mock:
        mock.put(CONFIG_URL, status_code=500, text="VM is locked (backup)")
        try:
            client.qemu.update_vm_config(
                node_name="pve", vmid=100,
                changes={"cipassword": SECRET_MARKER}, aspects=_aspects())
        except HttpInternalServerError as err:
            raised = err

    assert raised is not None
    assert SECRET_MARKER not in str(raised)
    return


def test_update_vm_config_rejects_bad_changes_without_request() -> None:
    """
        ``None``, a non-dict and an empty dict are API misuse.

        :returns: ``None``.
    """
    client = _client()
    refused = 0
    with requests_mock.Mocker() as mock:
        for changes in (None, [("cores", 2)], {}):
            try:
                client.qemu.update_vm_config(node_name="pve", vmid=100,
                                             changes=changes,
                                             aspects=_aspects())
            except SemanticError:
                refused += 1
        history = list(mock.request_history)

    assert refused == 3
    assert len(history) == 0
    return


def test_update_vm_config_async_posts_and_returns_handle() -> None:
    """
        ``update_vm_config_async`` POSTs the changes and returns a handle
        for the returned UPID, or ``None`` for ``data: null``.

        :returns: ``None``.
    """
    upid = "UPID:pve:0000A1B4:0001C3D6:65000002:qmconfig:100:root@pam:"
    client = _client()
    with requests_mock.Mocker() as mock:
        matcher = mock.post(CONFIG_URL, [{"json": {"data": upid}},
                                         {"json": {"data": None}}])
        handle = client.qemu.update_vm_config_async(
            node_name="pve", vmid=100, changes={"scsi1": "local-lvm:32"},
            aspects=_aspects())
        no_task = client.qemu.update_vm_config_async(
            node_name="pve", vmid=100, changes={"cores": 4},
            aspects=_aspects())
        first = mock.request_history[0]

    assert matcher.call_count == 2
    assert _form(first) == {"scsi1": "local-lvm:32"}
    assert handle is not None
    assert handle.upid == upid
    assert no_task is None
    return


# ----------------------------------------------------------------------
# Live round trip (real Proxmox node; skipped by default)
# ----------------------------------------------------------------------

def test_live_iso_upload_list_delete_round_trip() -> None:
    """
        Upload a small ISO, find it in the content listing, delete it with
        the percent-encoded volume id, and read a VM's firewall options.

        Needs ``RUN_LIVE_PROXMOX=1`` plus ``PROXMOX_HOST``,
        ``PROXMOX_TOKEN_ID``, ``PROXMOX_TOKEN_SECRET``, ``PROXMOX_NODE``,
        ``PROXMOX_ISO_STORAGE`` and ``PROXMOX_VMID``.  It writes to the
        storage, so it never runs in the gate.

        :returns: ``None``.
    """
    if os.environ.get("RUN_LIVE_PROXMOX", "0") != "1":
        raise SkipError("RUN_LIVE_PROXMOX != 1; needs a real Proxmox node.")

    needed = ["PROXMOX_HOST", "PROXMOX_TOKEN_ID", "PROXMOX_TOKEN_SECRET",
              "PROXMOX_NODE", "PROXMOX_ISO_STORAGE", "PROXMOX_VMID"]
    missing = [name for name in needed if len(os.environ.get(name, "")) == 0]
    if len(missing) > 0:
        raise SkipError("Live Proxmox settings missing: {}".format(
            ", ".join(missing)))

    credential = ProxmoxApiTokenCredential(
        identifier="proxmox-live", categories=["vm-venue"],
        token_id=os.environ["PROXMOX_TOKEN_ID"],
        secret=os.environ["PROXMOX_TOKEN_SECRET"],
    )
    client = ProxmoxClient(credential=credential,
                           host=os.environ["PROXMOX_HOST"])
    node = os.environ["PROXMOX_NODE"]
    storage = os.environ["PROXMOX_ISO_STORAGE"]
    vmid = int(os.environ["PROXMOX_VMID"])
    filename = "ccai-w10-live-test.iso"
    volid = "{}:iso/{}".format(storage, filename)

    handle = client.storage.upload_iso(node_name=node, storage=storage,
                                       filename=filename,
                                       payload=b"\x00" * 32768)
    if handle is not None:
        handle.wait()

    volids = [vol.volid for vol in client.storage.list_storage_content(
        node_name=node, storage=storage, content="iso")]
    assert volid in volids, volids

    delete_handle = client.storage.delete_volume(node_name=node,
                                                 storage=storage,
                                                 volid=volid)
    if delete_handle is not None:
        delete_handle.wait()

    options = client.firewall.get_vm_firewall_options(node_name=node,
                                                      vmid=vmid)
    assert isinstance(options, dict)
    return
