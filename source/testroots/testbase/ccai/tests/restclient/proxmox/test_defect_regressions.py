"""
    .. module:: test_defect_regressions
        :platform: Darwin, Linux, Unix, Windows
        :synopsis: Regression tests for the Mythos 2026-12 findings fixed in
                   the Proxmox VE client (MYT-176, MYT-236, MYT-449, MYT-609,
                   MYT-610, MYT-611, MYT-612, MYT-799, MYT-800).  HTTP is
                   intercepted with requests_mock; no Proxmox node is
                   contacted.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


from urllib.parse import parse_qs

import requests_mock

from ccai import testbase

from ccai.credentials.proxmoxapitokencredential import (
    ProxmoxApiTokenCredential
)
from ccai.errors.exceptions import (
    HttpConflictError, HttpInternalServerError
)

from ccai.restclient.proxmox.aspectsproxmox import AspectsProxmox
from ccai.restclient.proxmox.exceptions.proxmoxresponseerror import (
    ProxmoxResponseError
)
from ccai.restclient.proxmox.exceptions.proxmoxslotconflicterror import (
    ProxmoxSlotConflictError
)
from ccai.restclient.proxmox.proxmoxclient import ProxmoxClient
from ccai.restclient.proxmox.specs.proxmoxdiskspec import ProxmoxDiskSpec
from ccai.restclient.proxmox.specs.proxmoxnicspec import ProxmoxNicSpec
from ccai.restclient.proxmox.specs.proxmoxvmclonespec import (
    ProxmoxVmCloneSpec
)


HOST = "pve.example.test"
BASE = "https://pve.example.test:8006/api2/json"
CONFIG_URL = "{}/nodes/pve/qemu/100/config".format(BASE)
RELOAD_UPID = "UPID:pve:0000A1B2:0001C3D4:65000000:srvreload:networking:root@pam:"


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


def _put_form(request) -> dict:
    """
        Decode a recorded form-encoded request body.

        :param request: A requests_mock request record.

        :returns: The decoded form as ``{key: value}``.
    """
    decoded = parse_qs(request.text or "")
    rtnval = {key: values[0] for key, values in decoded.items()}
    return rtnval


# ----------------------------------------------------------------------
# MYT-176: attach_disk and allocated disks
# ----------------------------------------------------------------------

def test_myt176_attach_disk_is_noop_for_allocated_matching_disk() -> None:
    """
        A slot holding an allocated volume on the same storage with the same
        size is treated as present: no PUT.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get(CONFIG_URL,
                 json={"data": {"scsi1": "local-lvm:vm-100-disk-1,size=32G"}})
        mock.put(CONFIG_URL, json={"data": None})
        changed = client.qemu.attach_disk(
            node_name="pve", vmid=100,
            spec=ProxmoxDiskSpec(slot="scsi1", storage="local-lvm", size_gb=32),
            aspects=_aspects(),
        )
        puts = [req for req in mock.request_history if req.method == "PUT"]

    assert changed is False
    assert len(puts) == 0, "occupied slot overwritten"
    return


def test_myt176_attach_disk_matches_size_in_other_units() -> None:
    """
        A stored size in MiB or TiB is compared in GiB.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get(CONFIG_URL,
                 json={"data": {"scsi1": "local-lvm:vm-100-disk-1,size=1T",
                                "scsi2": "local-lvm:vm-100-disk-2,size=2048M"}})
        first = client.qemu.attach_disk(
            node_name="pve", vmid=100,
            spec=ProxmoxDiskSpec(slot="scsi1", storage="local-lvm",
                                 size_gb=1024),
            aspects=_aspects(),
        )
        second = client.qemu.attach_disk(
            node_name="pve", vmid=100,
            spec=ProxmoxDiskSpec(slot="scsi2", storage="local-lvm", size_gb=2),
            aspects=_aspects(),
        )

    assert first is False
    assert second is False
    return


def test_myt176_attach_disk_raises_when_slot_holds_other_disk() -> None:
    """
        A slot holding a different disk raises instead of being
        overwritten.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get(CONFIG_URL,
                 json={"data": {"scsi1": "local-lvm:vm-100-disk-1,size=16G"}})
        mock.put(CONFIG_URL, json={"data": None})
        with testbase.raises(ProxmoxSlotConflictError):
            client.qemu.attach_disk(
                node_name="pve", vmid=100,
                spec=ProxmoxDiskSpec(slot="scsi1", storage="local-lvm",
                                     size_gb=32),
                aspects=_aspects(),
            )
        puts = [req for req in mock.request_history if req.method == "PUT"]

    assert len(puts) == 0
    return


# ----------------------------------------------------------------------
# MYT-236: TLS verification default (decision D2)
# ----------------------------------------------------------------------

def test_myt236_verify_certificate_defaults_true() -> None:
    """
        The client verifies TLS certificates by default.

        :returns: ``None``.
    """
    client = ProxmoxClient(credential=_credential(), host=HOST)
    assert client._verify_certificate is True, "default must verify TLS"
    return


def test_myt236_verify_certificate_opt_out_still_works() -> None:
    """
        ``verify_certificate=False`` remains an explicit opt-out.

        :returns: ``None``.
    """
    client = ProxmoxClient(credential=_credential(), host=HOST,
                           verify_certificate=False)
    assert client._verify_certificate is False
    return


# ----------------------------------------------------------------------
# MYT-449: remote failures raise the standard HTTP errors (decision D23)
# ----------------------------------------------------------------------

def test_myt449_remote_500_is_catchable_as_exception() -> None:
    """
        A remote HTTP 500 raises :class:`HttpInternalServerError`, which an
        ``except Exception`` handler can catch.

        :returns: ``None``.
    """
    client = _client()
    caught = None
    with requests_mock.Mocker() as mock:
        mock.post("{}/nodes/pve/qemu/100/status/start".format(BASE),
                  status_code=500,
                  json={"data": None, "message": "VM 100 is locked (backup)"})
        try:
            client.qemu.start_vm(node_name="pve", vmid=100, aspects=_aspects())
        except Exception as err:
            caught = err

    assert isinstance(caught, HttpInternalServerError), repr(caught)
    assert "VM 100 is locked" in str(caught)
    return


def test_myt449_config_update_conflict_raises_http_error() -> None:
    """
        A failed config PUT raises the matching standard HTTP error.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get(CONFIG_URL, json={"data": {}})
        mock.put(CONFIG_URL, status_code=409, text="conflict")
        with testbase.raises(HttpConflictError):
            client.qemu.set_tags(node_name="pve", vmid=100, tags=["a"],
                                 aspects=_aspects())
    return


def test_myt449_malformed_body_raises_response_error() -> None:
    """
        A 2xx body that is not JSON raises :class:`ProxmoxResponseError`.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get("{}/nodes".format(BASE), text="<html>proxy</html>")
        with testbase.raises(ProxmoxResponseError):
            client.nodes.list(aspects=_aspects())
    return


def test_myt449_missing_upid_raises_response_error() -> None:
    """
        An async call answering without a UPID raises
        :class:`ProxmoxResponseError`.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.post("{}/nodes/pve/qemu/100/status/start".format(BASE),
                  json={"data": None})
        with testbase.raises(ProxmoxResponseError):
            client.qemu.start_vm(node_name="pve", vmid=100, aspects=_aspects())
    return


# ----------------------------------------------------------------------
# MYT-609: create_bridge applies the pending network configuration
# ----------------------------------------------------------------------

def test_myt609_create_bridge_applies_pending_config() -> None:
    """
        ``create_bridge`` POSTs with ``autostart=1``, then PUTs the network
        reload and waits for its task.

        :returns: ``None``.
    """
    client = _client()
    status_url = "{}/nodes/pve/tasks/{}/status".format(BASE, RELOAD_UPID)
    with requests_mock.Mocker() as mock:
        mock.get("{}/nodes/pve/network".format(BASE), json={"data": []})
        mock.post("{}/nodes/pve/network".format(BASE), json={"data": None})
        mock.put("{}/nodes/pve/network".format(BASE),
                 json={"data": RELOAD_UPID})
        mock.get(status_url,
                 json={"data": {"status": "stopped", "exitstatus": "OK"}})
        created = client.networks.create_bridge(node_name="pve",
                                                bridge="vmbr7",
                                                aspects=_aspects())
        history = list(mock.request_history)

    methods = [req.method for req in history]
    assert methods == ["GET", "POST", "PUT", "GET"], methods
    assert _put_form(history[1]) == {"iface": "vmbr7", "type": "bridge",
                                     "autostart": "1"}
    assert created is True
    return


def test_myt609_existing_bridge_is_noop() -> None:
    """
        An existing bridge is neither created nor reloaded.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get("{}/nodes/pve/network".format(BASE),
                 json={"data": [{"iface": "vmbr7", "type": "bridge"}]})
        created = client.networks.create_bridge(node_name="pve",
                                                bridge="vmbr7",
                                                aspects=_aspects())
        methods = [req.method for req in mock.request_history]

    assert created is False
    assert methods == ["GET"], methods
    return


# ----------------------------------------------------------------------
# MYT-610: task handles poll the node named in the UPID
# ----------------------------------------------------------------------

def test_myt610_clone_handle_polls_the_node_in_the_upid() -> None:
    """
        A cross-node clone is polled on the node that runs the worker.

        :returns: ``None``.
    """
    client = _client()
    upid = "UPID:pve1:00001234:00005678:65000000:qmclone:9000:root@pam:"
    with requests_mock.Mocker() as mock:
        mock.post("{}/nodes/pve1/qemu/9000/clone".format(BASE),
                  json={"data": upid})
        handle = client.qemu.clone_vm(
            node_name="pve1", source_vmid=9000,
            spec=ProxmoxVmCloneSpec(newid=101, target_node="pve2"),
            aspects=_aspects(),
        )

    assert handle.node_name == "pve1", handle.node_name
    return


def test_myt610_unparseable_upid_falls_back_to_request_node() -> None:
    """
        A UPID that cannot be parsed is polled on the request node.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.post("{}/nodes/pve/qemu/100/status/start".format(BASE),
                  json={"data": "not-a-upid"})
        handle = client.qemu.start_vm(node_name="pve", vmid=100,
                                      aspects=_aspects())

    assert handle.node_name == "pve"
    return


# ----------------------------------------------------------------------
# MYT-611: attach_nic compares parsed fields and keeps the MAC
# ----------------------------------------------------------------------

def test_myt611_attach_nic_is_noop_for_stored_form_with_mac() -> None:
    """
        A stored ``<model>=<mac>,bridge=...`` NIC on the requested bridge is
        already in shape.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get(CONFIG_URL, json={
            "data": {"net0": "virtio=BC:24:11:5E:0A:7C,bridge=vmbr1"}
        })
        mock.put(CONFIG_URL, json={"data": None})
        changed = client.qemu.attach_nic(
            node_name="pve", vmid=100,
            spec=ProxmoxNicSpec(slot="net0", bridge="vmbr1"),
            aspects=_aspects(),
        )

    assert changed is False, "NIC rewritten although already on vmbr1"
    return


def test_myt611_attach_nic_does_not_match_bridge_prefix() -> None:
    """
        ``vmbr10`` with a tag is not the requested untagged ``vmbr1``.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get(CONFIG_URL,
                 json={"data": {"net0": "virtio,bridge=vmbr10,tag=5"}})
        mock.put(CONFIG_URL, json={"data": None})
        changed = client.qemu.attach_nic(
            node_name="pve", vmid=100,
            spec=ProxmoxNicSpec(slot="net0", bridge="vmbr1"),
            aspects=_aspects(),
        )
        puts = [req for req in mock.request_history if req.method == "PUT"]

    assert changed is True, "vmbr10 reported as matching vmbr1"
    assert _put_form(puts[0]) == {"net0": "virtio,bridge=vmbr1"}
    return


def test_myt611_attach_nic_preserves_existing_mac_when_rewriting() -> None:
    """
        Rewriting a NIC keeps its MAC address.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get(CONFIG_URL, json={
            "data": {"net0": "virtio=BC:24:11:5E:0A:7C,bridge=vmbr1"}
        })
        mock.put(CONFIG_URL, json={"data": None})
        client.qemu.attach_nic(
            node_name="pve", vmid=100,
            spec=ProxmoxNicSpec(slot="net0", bridge="vmbr1", vlan_tag=20),
            aspects=_aspects(),
        )
        puts = [req for req in mock.request_history if req.method == "PUT"]

    assert _put_form(puts[0]) == {
        "net0": "virtio=BC:24:11:5E:0A:7C,bridge=vmbr1,tag=20"
    }
    return


# ----------------------------------------------------------------------
# MYT-612: snippets cannot be written through the API (decision D35)
# ----------------------------------------------------------------------

def test_myt612_upload_snippet_fails_fast_without_request() -> None:
    """
        ``upload_snippet`` raises :class:`NotImplementedError` and sends
        nothing.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.post(requests_mock.ANY, json={"data": None})
        with testbase.raises(NotImplementedError):
            client.storage.upload_snippet(node_name="pve", storage="local",
                                          filename="user-data.yaml",
                                          content="#cloud-config\n",
                                          aspects=_aspects())
        call_count = mock.call_count

    assert call_count == 0
    return


def test_myt612_set_cloud_init_user_data_fails_fast_without_request() -> None:
    """
        ``set_cloud_init_user_data`` raises :class:`NotImplementedError`
        and sends nothing.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.put(requests_mock.ANY, json={"data": None})
        mock.get(requests_mock.ANY, json={"data": {}})
        with testbase.raises(NotImplementedError):
            client.qemu.set_cloud_init_user_data(
                node_name="pve", vmid=100,
                user_data="user=local:snippets/user-data.yaml",
                aspects=_aspects(),
            )
        call_count = mock.call_count

    assert call_count == 0
    return


# ----------------------------------------------------------------------
# MYT-799: only the guest's own missing config means "already absent"
# ----------------------------------------------------------------------

def test_myt799_destroy_vm_does_not_swallow_missing_storage_error() -> None:
    """
        A 500 about a missing storage raises.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.delete("{}/nodes/pve/qemu/100".format(BASE), status_code=500,
                    json={"data": None,
                          "message": "storage 'old-nfs' does not exist\n"})
        with testbase.raises(HttpInternalServerError):
            client.qemu.destroy_vm(node_name="pve", vmid=100,
                                   aspects=_aspects())
    return


def test_myt799_destroy_vm_missing_config_is_noop() -> None:
    """
        A 500 saying this VM's config file does not exist is a no-op.

        :returns: ``None``.
    """
    client = _client()
    message = ("Configuration file 'nodes/pve/qemu-server/100.conf' "
               "does not exist\n")
    with requests_mock.Mocker() as mock:
        mock.delete("{}/nodes/pve/qemu/100".format(BASE), status_code=500,
                    json={"data": None, "message": message})
        handle = client.qemu.destroy_vm(node_name="pve", vmid=100,
                                        aspects=_aspects())

    assert handle is None
    return


def test_myt799_destroy_container_other_vmid_config_raises() -> None:
    """
        A missing config of a different guest is not this container's
        absence.

        :returns: ``None``.
    """
    client = _client()
    message = "Configuration file 'nodes/pve/lxc/1000.conf' does not exist\n"
    with requests_mock.Mocker() as mock:
        mock.delete("{}/nodes/pve/lxc/100".format(BASE), status_code=500,
                    json={"data": None, "message": message})
        with testbase.raises(HttpInternalServerError):
            client.lxc.destroy_container(node_name="pve", vmid=100,
                                         aspects=_aspects())
    return


def test_myt799_destroy_container_missing_config_is_noop() -> None:
    """
        A 500 saying this container's config file does not exist is a
        no-op.

        :returns: ``None``.
    """
    client = _client()
    message = "Configuration file 'nodes/pve/lxc/100.conf' does not exist\n"
    with requests_mock.Mocker() as mock:
        mock.delete("{}/nodes/pve/lxc/100".format(BASE), status_code=500,
                    json={"data": None, "message": message})
        handle = client.lxc.destroy_container(node_name="pve", vmid=100,
                                              aspects=_aspects())

    assert handle is None
    return


# ----------------------------------------------------------------------
# MYT-800: the authenticated session is reused
# ----------------------------------------------------------------------

def test_myt800_session_is_reused_across_calls() -> None:
    """
        Consecutive token-authenticated calls share one session.

        :returns: ``None``.
    """
    client = _client()
    with requests_mock.Mocker() as mock:
        mock.get("{}/nodes".format(BASE), json={"data": []})
        client.nodes.list(aspects=_aspects())
        first = client._session
        client.nodes.list(aspects=_aspects())
        second = client._session

    assert first is second, "a new requests.Session was built per call"
    return


def test_myt800_ticket_session_replaced_after_remint() -> None:
    """
        A re-minted ticket replaces the cached session; an unchanged ticket
        keeps it.

        :returns: ``None``.
    """
    class _TicketCredential:
        username = "root@pam"
        password = "rootpassword"
        token_id = "root@pam!ignored"
        secret = "ignored"

    client = ProxmoxClient(credential=_TicketCredential(), host=HOST,
                           aspects=_aspects())
    with requests_mock.Mocker() as mock:
        mock.post("{}/access/ticket".format(BASE), [
            {"json": {"data": {"ticket": "PVE:t1",
                               "CSRFPreventionToken": "c1"}}},
            {"json": {"data": {"ticket": "PVE:t2",
                               "CSRFPreventionToken": "c2"}}},
        ])
        mock.get("{}/nodes".format(BASE), json={"data": []})
        client.nodes.list(aspects=_aspects())
        first = client._session
        client.nodes.list(aspects=_aspects())
        second = client._session
        client._ticket_minted_at = 0.0
        client.nodes.list(aspects=_aspects())
        third = client._session
        cookie = third.cookies.get("PVEAuthCookie")

    assert first is second
    assert third is not first
    assert cookie == "PVE:t2"
    return
