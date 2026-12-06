"""
    .. module:: qemugroup
        :platform: Darwin, Linux, Unix, Windows
        :synopsis: Module that contains the :class:`QemuGroup` api group
                   exposing the Proxmox VE QEMU virtual-machine endpoints.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


import os
import time

from typing import Any, Dict, List, Optional, Tuple

from ccai.errors.exceptions import SemanticError

from ccai.restclient.base.restapigroup import RestApiGroup

from ccai.restclient.proxmox.aspectsproxmox import (
    AspectsProxmox, DEFAULT_PROXMOX_ASPECTS
)
from ccai.restclient.proxmox.apigroups.groupsupport import (
    compose_leaf, extract_data, extract_data_list, is_missing_guest_config,
    raise_for_status, require_form_body, require_node_name, require_vmid,
    upid_node_name
)
from ccai.restclient.proxmox.exceptions.proxmoxresponseerror import (
    ProxmoxResponseError
)
from ccai.restclient.proxmox.exceptions.proxmoxslotconflicterror import (
    ProxmoxSlotConflictError
)
from ccai.restclient.proxmox.model.proxmoxtaskhandle import ProxmoxTaskHandle
from ccai.restclient.proxmox.model.proxmoxvmstatus import ProxmoxVmStatus
from ccai.restclient.proxmox.specs.proxmoxvmclonespec import ProxmoxVmCloneSpec
from ccai.restclient.proxmox.specs.proxmoxvmcreatespec import ProxmoxVmCreateSpec
from ccai.restclient.proxmox.specs.proxmoxdiskspec import ProxmoxDiskSpec
from ccai.restclient.proxmox.specs.proxmoxnicspec import ProxmoxNicSpec


def build_task_handle(*, client: Any, node_name: str,
                      response: Any, action: str) -> ProxmoxTaskHandle:
    """
        Build a :class:`ProxmoxTaskHandle` from a Proxmox response whose
        ``data`` member carries a UPID.

        The task is polled on the node named in the UPID, which is where the
        worker runs and its task log lives; ``node_name`` (the node the
        request was sent to) is used only when the UPID cannot be parsed.

        :param client: The owning :class:`ProxmoxClient`.
        :param node_name: The node the request was sent to.
        :param response: The :class:`requests.Response` from an async call.
        :param action: A short description of the attempted action.

        :returns: A :class:`ProxmoxTaskHandle` bound to the returned UPID.

        :raises: :class:`ProxmoxResponseError` when no UPID was returned.
    """
    upid = extract_data(response=response, action=action)
    if upid is None or not isinstance(upid, str) or len(upid) == 0:
        err_msg_lines = ["Proxmox async call returned no UPID."]
        err_msg_lines.append("ACTION: {}".format(action))
        err_msg = os.linesep.join(err_msg_lines)
        raise ProxmoxResponseError(err_msg)

    task_node = upid_node_name(upid=upid)
    if task_node is None:
        task_node = node_name

    rtnval = ProxmoxTaskHandle(upid=upid, node_name=task_node, client=client)
    return rtnval


def build_optional_task_handle(*, client: Any, node_name: str,
                               response: Any, action: str
                               ) -> Optional[ProxmoxTaskHandle]:
    """
        Build a :class:`ProxmoxTaskHandle` for an endpoint that answers
        either with a UPID (work continues in a task) or with
        ``data: null`` (the work finished within the call).

        :param client: The owning :class:`ProxmoxClient`.
        :param node_name: The node the request was sent to.
        :param response: The :class:`requests.Response` from the call.
        :param action: A short description of the attempted action.

        :returns: A :class:`ProxmoxTaskHandle` bound to the returned UPID,
            or ``None`` when the response carried ``data: null``.

        :raises: An ``Http*Error`` when the response is not 2xx;
            :class:`ProxmoxResponseError` when ``data`` is neither ``null``
            nor a UPID string.
    """
    data = extract_data(response=response, action=action)
    if data is None:
        rtnval: Optional[ProxmoxTaskHandle] = None
        return rtnval

    rtnval = build_task_handle(client=client, node_name=node_name,
                               response=response, action=action)
    return rtnval


# Keys of the Proxmox ``netN`` property string.  A leading ``<model>=<mac>``
# pair uses the model name as its key and is recognised by not being one of
# these.
_NIC_OPTION_KEYS = ("model", "bridge", "firewall", "link_down", "macaddr",
                    "mtu", "queues", "rate", "tag", "trunks")


def parse_nic_config(*, value: str) -> Dict[str, str]:
    """
        Parse a stored Proxmox ``netN`` value into its fields.

        Proxmox stores a NIC as ``<model>=<macaddr>,bridge=<bridge>[,...]``
        (or ``model=<model>,macaddr=...``, or a bare ``<model>``).  The
        result always uses the ``model`` and ``macaddr`` keys.

        :param value: The stored ``netN`` value.

        :returns: A dict of the NIC fields (``model``, ``macaddr``,
            ``bridge``, ``tag``, ``firewall`` ...), values as strings.
    """
    rtnval: Dict[str, str] = {}
    for token in str(value).split(","):
        token = token.strip()
        if len(token) == 0:
            continue
        if "=" not in token:
            rtnval["model"] = token
            continue
        key, field_value = token.split("=", 1)
        if key in _NIC_OPTION_KEYS:
            rtnval[key] = field_value
        else:
            rtnval["model"] = key
            rtnval["macaddr"] = field_value
    return rtnval


def nic_config_matches(*, fields: Dict[str, str],
                       spec: ProxmoxNicSpec) -> bool:
    """
        Report whether parsed NIC fields carry the configuration ``spec``
        asks for (model, bridge, VLAN tag and firewall flag).

        :param fields: The fields from :func:`parse_nic_config`.
        :param spec: The requested :class:`ProxmoxNicSpec`.

        :returns: ``True`` when every requested field matches.
    """
    wanted_tag = None
    if spec.vlan_tag is not None:
        wanted_tag = str(spec.vlan_tag)
    wanted_firewall = "1" if spec.firewall is True else "0"

    rtnval = (fields.get("model", None) == spec.model
              and fields.get("bridge", None) == spec.bridge
              and fields.get("tag", None) == wanted_tag
              and fields.get("firewall", "0") == wanted_firewall)
    return rtnval


_SIZE_UNITS_IN_GIB = {"K": 1.0 / (1024 * 1024), "M": 1.0 / 1024,
                      "G": 1.0, "T": 1024.0}


def parse_disk_config(*, value: str) -> Tuple[Optional[str], Optional[float]]:
    """
        Parse a stored Proxmox disk value into its storage and size.

        Proxmox stores an allocated disk as ``[file=]<storage>:<volume>,
        size=<n><K|M|G|T>[,...]``.

        :param value: The stored disk value.

        :returns: ``(storage, size_gib)``; either is ``None`` when the
            value does not carry it (a pass-through device, a CD-ROM ...).
    """
    storage: Optional[str] = None
    size_gib: Optional[float] = None

    tokens = str(value).split(",")
    volume = tokens[0].strip()
    if volume.startswith("file="):
        volume = volume[len("file="):]
    if ":" in volume:
        storage = volume.split(":", 1)[0]

    for token in tokens[1:]:
        token = token.strip()
        if token.startswith("size="):
            size_text = token[len("size="):]
            unit = size_text[-1:].upper()
            number = size_text
            factor = 1.0 / (1024 * 1024 * 1024)
            if unit in _SIZE_UNITS_IN_GIB:
                number = size_text[:-1]
                factor = _SIZE_UNITS_IN_GIB[unit]
            try:
                size_gib = float(number) * factor
            except ValueError:
                size_gib = None

    rtnval = (storage, size_gib)
    return rtnval


class QemuGroup(RestApiGroup):
    """
        :class:`QemuGroup` exposes the Proxmox VE QEMU virtual-machine
        endpoints — creation, clone-from-template, lifecycle power
        operations, disk and NIC management, template conversion, and
        cloud-init configuration.  Every async operation returns a
        :class:`ProxmoxTaskHandle`.
    """

    def create_vm(self, *, node_name: str, spec: ProxmoxVmCreateSpec,
                  aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                  ) -> ProxmoxTaskHandle:
        """
            Create a QEMU virtual machine.

            :param node_name: The target node.
            :param spec: The :class:`ProxmoxVmCreateSpec` to apply.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the create task.

            :raises: :class:`SemanticError` when ``node_name`` is empty.
        """
        require_node_name(node_name=node_name)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu"])
        response = client.request(method="POST", leaf=leaf,
                                  form_body=spec.to_params(), aspects=aspects)
        rtnval = build_task_handle(client=client, node_name=node_name,
                                   response=response, action="create vm")
        return rtnval

    def clone_vm(self, *, node_name: str, source_vmid: int,
                 spec: ProxmoxVmCloneSpec,
                 aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                 ) -> ProxmoxTaskHandle:
        """
            Clone a QEMU virtual machine from a template.

            :param node_name: The node hosting the source template.
            :param source_vmid: The numeric id of the source template.
            :param spec: The :class:`ProxmoxVmCloneSpec` to apply.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the clone task.

            :raises: :class:`SemanticError` when ``node_name`` is empty or
                ``source_vmid`` is invalid.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=source_vmid)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu",
                                   str(source_vmid), "clone"])
        response = client.request(method="POST", leaf=leaf,
                                  form_body=spec.to_params(), aspects=aspects)
        # The clone worker runs on the node the request was sent to, even
        # when the clone lands on spec.target_node; build_task_handle polls
        # the node named in the UPID.
        rtnval = build_task_handle(client=client, node_name=node_name,
                                   response=response, action="clone vm")
        return rtnval

    def get_vm_status(self, *, node_name: str, vmid: int,
                      aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                      ) -> ProxmoxVmStatus:
        """
            Retrieve the current status of a virtual machine.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxVmStatus` record.

            :raises: :class:`SemanticError` when arguments are invalid.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu", str(vmid),
                                   "status", "current"])
        response = client.request(method="GET", leaf=leaf, aspects=aspects)
        data = extract_data(response=response, action="get vm status")

        detail = data if isinstance(data, dict) else {}
        if "vmid" not in detail:
            detail["vmid"] = vmid
        rtnval = ProxmoxVmStatus.from_dict(detail)
        return rtnval

    def list_vms(self, *, node_name: str,
                 aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                 ) -> List[ProxmoxVmStatus]:
        """
            List every QEMU virtual machine on a node.

            :param node_name: The node to query.
            :param aspects: Behaviour control for the call.

            :returns: A list of :class:`ProxmoxVmStatus` records.

            :raises: :class:`SemanticError` when ``node_name`` is empty.
        """
        require_node_name(node_name=node_name)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu"])
        response = client.request(method="GET", leaf=leaf, aspects=aspects)
        entries = extract_data_list(response=response, action="list vms")

        rtnval: List[ProxmoxVmStatus] = []
        for entry in entries:
            rtnval.append(ProxmoxVmStatus.from_dict(entry))

        return rtnval

    def list_templates(self, *, node_name: str,
                       aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                       ) -> List[ProxmoxVmStatus]:
        """
            List the QEMU virtual machines on a node that are templates.

            :param node_name: The node to query.
            :param aspects: Behaviour control for the call.

            :returns: A list of template :class:`ProxmoxVmStatus` records.

            :raises: :class:`SemanticError` when ``node_name`` is empty.
        """
        all_vms = self.list_vms(node_name=node_name, aspects=aspects)

        rtnval: List[ProxmoxVmStatus] = []
        for vm in all_vms:
            if vm.template is True:
                rtnval.append(vm)

        return rtnval

    def start_vm(self, *, node_name: str, vmid: int,
                 aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                 ) -> ProxmoxTaskHandle:
        """
            Start a virtual machine.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the start task.
        """
        rtnval = self._power_action(node_name=node_name, vmid=vmid,
                                    power="start", aspects=aspects)
        return rtnval

    def stop_vm(self, *, node_name: str, vmid: int,
                aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                ) -> ProxmoxTaskHandle:
        """
            Stop a virtual machine (immediate power-off).

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the stop task.
        """
        rtnval = self._power_action(node_name=node_name, vmid=vmid,
                                    power="stop", aspects=aspects)
        return rtnval

    def reboot_vm(self, *, node_name: str, vmid: int,
                  aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                  ) -> ProxmoxTaskHandle:
        """
            Reboot a virtual machine.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the reboot task.
        """
        rtnval = self._power_action(node_name=node_name, vmid=vmid,
                                    power="reboot", aspects=aspects)
        return rtnval

    def shutdown_vm(self, *, node_name: str, vmid: int,
                    aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                    ) -> ProxmoxTaskHandle:
        """
            Gracefully shut down a virtual machine.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the shutdown task.
        """
        rtnval = self._power_action(node_name=node_name, vmid=vmid,
                                    power="shutdown", aspects=aspects)
        return rtnval

    def destroy_vm(self, *, node_name: str, vmid: int,
                   aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                   ) -> Optional[ProxmoxTaskHandle]:
        """
            Destroy a virtual machine.  A request that targets an absent
            vmid (HTTP 404, or Proxmox's "Configuration file ... does not
            exist" for this vmid) succeeds as a no-op and returns ``None``;
            every other failure raises.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the destroy task, or
                ``None`` when the VM was already absent.

            :raises: :class:`SemanticError` when arguments are invalid.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu", str(vmid)])
        response = client.request(method="DELETE", leaf=leaf, aspects=aspects)

        if response.status_code == 404:
            rtnval: Optional[ProxmoxTaskHandle] = None
            return rtnval
        if is_missing_guest_config(response=response,
                                   config_dir="qemu-server", vmid=vmid):
            rtnval = None
            return rtnval

        rtnval = build_task_handle(client=client, node_name=node_name,
                                   response=response, action="destroy vm")
        return rtnval

    def convert_to_template(self, *, node_name: str, vmid: int,
                            aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                            ) -> ProxmoxTaskHandle:
        """
            Convert a stopped virtual machine into a template.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the conversion task.

            :raises: :class:`SemanticError` when arguments are invalid.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu", str(vmid),
                                   "template"])
        response = client.request(method="POST", leaf=leaf, aspects=aspects)
        rtnval = build_task_handle(client=client, node_name=node_name,
                                   response=response,
                                   action="convert to template")
        return rtnval

    def set_cloud_init_user_data(self, *, node_name: str, vmid: int,
                                 user_data: str,
                                 aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                                 ) -> None:
        """
            Set the cloud-init custom user-data reference on a VM config.

            NOT SUPPORTED: this always raises without contacting Proxmox.
            The ``cicustom`` reference points at a snippet file, and the
            Proxmox VE API offers no way to write one
            (:meth:`StorageGroup.upload_snippet` fails for the same reason),
            so custom cloud-init user-data has no supported delivery route
            through this client yet.  Use the built-in cloud-init options
            (``set_ip_config`` ...) until a supported route lands.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param user_data: The ``cicustom`` config value referencing a
                cloud-init user snippet.
            :param aspects: Behaviour control for the call.

            :returns: Never returns.

            :raises: :class:`NotImplementedError` always.
        """
        err_msg_lines = ["ProxmoxClient.qemu.set_cloud_init_user_data is "
                         "not supported."]
        err_msg_lines.append("REASON: custom cloud-init user-data needs a "
                             "snippet file, and the Proxmox VE API has no "
                             "endpoint that writes one (storage upload "
                             "accepts only iso, vztmpl and import content).")
        err_msg_lines.append("NODE: {}".format(node_name))
        err_msg_lines.append("VMID: {}".format(vmid))
        err_msg_lines.append("CICUSTOM: {}".format(user_data))
        err_msg = os.linesep.join(err_msg_lines)
        raise NotImplementedError(err_msg)

    def set_tags(self, *, node_name: str, vmid: int, tags: List[str],
                 aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS) -> bool:
        """
            Set the Proxmox tag list on a VM config.  Proxmox stores tags as
            a single semicolon-delimited string; when the live config
            already carries the requested set the call is a no-op (the
            idempotent contract).

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param tags: The ordered list of tag strings to set.
            :param aspects: Behaviour control for the call.

            :returns: ``True`` when a config change was issued, ``False``
                when the tag set was already in shape.

            :raises: :class:`SemanticError` when arguments are invalid.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)
        if tags is None:
            raise SemanticError("'tags' must be a list of tag strings.")

        desired_value = ";".join(tags)

        config = self._get_config(node_name=node_name, vmid=vmid,
                                  aspects=aspects)
        if config.get("tags", "") == desired_value:
            rtnval = False
            return rtnval

        self._update_config(node_name=node_name, vmid=vmid,
                             changes={"tags": desired_value}, aspects=aspects)
        rtnval = True
        return rtnval

    def set_ip_config(self, *, node_name: str, vmid: int, slot: str,
                      value: str,
                      aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                      ) -> bool:
        """
            Set a cloud-init ``ipconfigN`` value on a VM config.  When the
            live config already carries the requested value the call is a
            no-op (the idempotent contract).

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param slot: The ip-config slot (e.g. ``ipconfig0``).
            :param value: The ip-config value (e.g. ``ip=dhcp``).
            :param aspects: Behaviour control for the call.

            :returns: ``True`` when a config change was issued, ``False``
                when the slot was already in shape.

            :raises: :class:`SemanticError` when arguments are invalid.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)
        if slot is None or len(slot) == 0:
            raise SemanticError("'slot' must be a non-empty string.")
        if value is None or len(value) == 0:
            raise SemanticError("'value' must be a non-empty string.")

        config = self._get_config(node_name=node_name, vmid=vmid,
                                  aspects=aspects)
        if config.get(slot, None) == value:
            rtnval = False
            return rtnval

        self._update_config(node_name=node_name, vmid=vmid,
                             changes={slot: value}, aspects=aspects)
        rtnval = True
        return rtnval

    def attach_disk(self, *, node_name: str, vmid: int,
                    spec: ProxmoxDiskSpec,
                    aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS) -> bool:
        """
            Attach a virtual disk to a VM.  When the slot already carries
            the requested disk the call is a no-op (idempotent contract).

            ``<storage>:<size>`` is Proxmox's syntax to allocate a NEW
            volume, while the stored config holds the allocated volume
            (``<storage>:vm-<vmid>-disk-<n>,size=<n>G``).  An occupied slot
            is therefore parsed: same storage and same size (or no size
            recorded) means the disk is present.  An occupied slot holding a
            different disk raises instead of being overwritten, because a
            PUT would detach the existing volume and allocate a new one.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param spec: The :class:`ProxmoxDiskSpec` describing the disk.
            :param aspects: Behaviour control for the call.

            :returns: ``True`` when a config change was issued, ``False``
                when the slot was already in shape.

            :raises: :class:`ProxmoxSlotConflictError` when the slot holds a
                different disk.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)

        config = self._get_config(node_name=node_name, vmid=vmid,
                                  aspects=aspects)
        desired_value = spec.to_config_value()
        existing_value = config.get(spec.slot, None)
        if existing_value == desired_value:
            rtnval = False
            return rtnval

        if existing_value is not None:
            storage, size_gib = parse_disk_config(value=existing_value)
            same_storage = storage == spec.storage
            same_size = size_gib is None or abs(size_gib - spec.size_gb) < 1e-6
            if same_storage is True and same_size is True:
                rtnval = False
                return rtnval

            err_msg_lines = ["VM disk slot is already occupied by a "
                             "different disk."]
            err_msg_lines.append("NODE: {}".format(node_name))
            err_msg_lines.append("VMID: {}".format(vmid))
            err_msg_lines.append("SLOT: {}".format(spec.slot))
            err_msg_lines.append("EXISTING: {}".format(existing_value))
            err_msg_lines.append("REQUESTED: {}".format(desired_value))
            err_msg = os.linesep.join(err_msg_lines)
            raise ProxmoxSlotConflictError(err_msg)

        self._update_config(node_name=node_name, vmid=vmid,
                             changes={spec.slot: desired_value},
                             aspects=aspects)
        rtnval = True
        return rtnval

    def detach_disk(self, *, node_name: str, vmid: int, disk_slot: str,
                    aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS) -> bool:
        """
            Detach a virtual disk from a VM.  When the slot is already
            absent the call is a no-op (idempotent contract).

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param disk_slot: The disk slot to detach (e.g. ``scsi1``).
            :param aspects: Behaviour control for the call.

            :returns: ``True`` when a detach was issued, ``False`` when the
                slot was already absent.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)
        if disk_slot is None or len(disk_slot) == 0:
            raise SemanticError("'disk_slot' must be a non-empty string.")

        config = self._get_config(node_name=node_name, vmid=vmid,
                                  aspects=aspects)
        if disk_slot not in config:
            rtnval = False
            return rtnval

        self._update_config(node_name=node_name, vmid=vmid,
                             changes={"delete": disk_slot}, aspects=aspects)
        rtnval = True
        return rtnval

    def attach_nic(self, *, node_name: str, vmid: int, spec: ProxmoxNicSpec,
                   aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS) -> bool:
        """
            Attach a network interface to a VM.  When the slot already
            carries the requested config the call is a no-op (idempotent
            contract).

            The stored value (``<model>=<mac>,bridge=...``) is parsed and
            compared field by field (model, bridge, VLAN tag, firewall).
            When the slot must be rewritten, its existing MAC address is
            kept so the guest's interface identity does not change.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param spec: The :class:`ProxmoxNicSpec` describing the NIC.
            :param aspects: Behaviour control for the call.

            :returns: ``True`` when a config change was issued, ``False``
                when the slot was already in shape.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)

        config = self._get_config(node_name=node_name, vmid=vmid,
                                  aspects=aspects)
        desired_value = spec.to_config_value()
        existing_value = config.get(spec.slot, None)
        if existing_value is not None:
            fields = parse_nic_config(value=existing_value)
            if nic_config_matches(fields=fields, spec=spec) is True:
                rtnval = False
                return rtnval
            desired_value = spec.to_config_value(
                macaddr=fields.get("macaddr", None)
            )

        self._update_config(node_name=node_name, vmid=vmid,
                             changes={spec.slot: desired_value},
                             aspects=aspects)
        rtnval = True
        return rtnval

    def detach_nic(self, *, node_name: str, vmid: int, nic_slot: str,
                   aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS) -> bool:
        """
            Detach a network interface from a VM.  When the slot is already
            absent the call is a no-op (idempotent contract).

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param nic_slot: The NIC slot to detach (e.g. ``net0``).
            :param aspects: Behaviour control for the call.

            :returns: ``True`` when a detach was issued, ``False`` when the
                slot was already absent.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)
        if nic_slot is None or len(nic_slot) == 0:
            raise SemanticError("'nic_slot' must be a non-empty string.")

        config = self._get_config(node_name=node_name, vmid=vmid,
                                  aspects=aspects)
        if nic_slot not in config:
            rtnval = False
            return rtnval

        self._update_config(node_name=node_name, vmid=vmid,
                             changes={"delete": nic_slot}, aspects=aspects)
        rtnval = True
        return rtnval

    def get_vm_config(self, *, node_name: str, vmid: int,
                      aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                      ) -> Dict[str, Any]:
        """
            Read a VM's configuration
            (``GET /nodes/<node>/qemu/<vmid>/config``).

            The values are returned as Proxmox sends them: property strings
            such as ``net0`` and ``scsi0`` are not parsed.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param aspects: Behaviour control for the call.

            :returns: The config dictionary (empty when Proxmox returns no
                object).

            :raises: :class:`SemanticError` when arguments are invalid; an
                ``Http*Error`` when Proxmox answers with a non-2xx status.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)

        rtnval = self._get_config(node_name=node_name, vmid=vmid,
                                  aspects=aspects)
        return rtnval

    def update_vm_config(self, *, node_name: str, vmid: int,
                         changes: Dict[str, Any],
                         aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                         ) -> None:
        """
            Set VM configuration keys synchronously
            (``PUT /nodes/<node>/qemu/<vmid>/config``).

            ``changes`` is sent form-encoded as given, so values use the
            Proxmox wire form (``1``/``0`` for booleans, property strings
            for devices).  The Proxmox keys ``delete`` (a comma-separated
            list of keys to remove) and ``digest`` may be included.  Values
            never appear in error messages.  Proxmox refuses a synchronous
            update that would start a long-running task (allocating a new
            disk, for example); use :meth:`update_vm_config_async` for those.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param changes: The config keys to set.
            :param aspects: Behaviour control for the call.

            :returns: ``None``.

            :raises: :class:`SemanticError` when arguments are invalid; an
                ``Http*Error`` when Proxmox answers with a non-2xx status.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)
        require_form_body(name="changes", value=changes)

        self._update_config(node_name=node_name, vmid=vmid, changes=changes,
                            aspects=aspects)
        return

    def update_vm_config_async(self, *, node_name: str, vmid: int,
                               changes: Dict[str, Any],
                               aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                               ) -> Optional[ProxmoxTaskHandle]:
        """
            Set VM configuration keys asynchronously
            (``POST /nodes/<node>/qemu/<vmid>/config``).

            ``changes`` is encoded as in :meth:`update_vm_config`.  Proxmox
            starts a task when the change needs one (allocating a disk, for
            example) and otherwise applies the change within the call.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param changes: The config keys to set.
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the update task, or
                ``None`` when Proxmox applied the change without a task.

            :raises: :class:`SemanticError` when arguments are invalid; an
                ``Http*Error`` when Proxmox answers with a non-2xx status;
                :class:`ProxmoxResponseError` when the answer is neither a
                UPID nor ``null``.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)
        require_form_body(name="changes", value=changes)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu", str(vmid),
                                   "config"])
        response = client.request(method="POST", leaf=leaf, form_body=changes,
                                  aspects=aspects)
        rtnval = build_optional_task_handle(client=client, node_name=node_name,
                                            response=response,
                                            action="update vm config (async)")
        return rtnval

    def wait_for_power_state(self, *, node_name: str, vmid: int,
                             desired_state: str,
                             aspects: AspectsProxmox = DEFAULT_PROXMOX_ASPECTS
                             ) -> ProxmoxVmStatus:
        """
            Poll the VM status until it reaches a desired power state.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param desired_state: The status to wait for (``running``,
                ``stopped``, ...).
            :param aspects: Behaviour control supplying the poll interval
                and completion timeout.

            :returns: The :class:`ProxmoxVmStatus` once the state is reached.

            :raises: :class:`TimeoutError` when the completion timeout
                elapses before the desired state is reached.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)

        interval = aspects.task_poll_interval_seconds
        timeout = aspects.completion_timeout
        start = time.monotonic()
        deadline = start + timeout

        rtnval: Optional[ProxmoxVmStatus] = None
        while True:
            status = self.get_vm_status(node_name=node_name, vmid=vmid,
                                        aspects=aspects)
            if status.status == desired_state:
                rtnval = status
                break

            now = time.monotonic()
            if now >= deadline:
                err_msg_lines = ["VM did not reach the desired power state "
                                 "before the configured timeout."]
                err_msg_lines.append("VMID: {}".format(vmid))
                err_msg_lines.append("DESIRED: {}".format(desired_state))
                err_msg_lines.append("OBSERVED: {}".format(status.status))
                err_msg = os.linesep.join(err_msg_lines)
                raise TimeoutError(err_msg)

            time.sleep(interval)

        return rtnval

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _power_action(self, *, node_name: str, vmid: int, power: str,
                      aspects: AspectsProxmox) -> ProxmoxTaskHandle:
        """
            Issue a VM power-state transition.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param power: The status sub-path (``start``, ``stop``, ...).
            :param aspects: Behaviour control for the call.

            :returns: A :class:`ProxmoxTaskHandle` for the power task.
        """
        require_node_name(node_name=node_name)
        require_vmid(vmid=vmid)

        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu", str(vmid),
                                   "status", power])
        response = client.request(method="POST", leaf=leaf, aspects=aspects)
        rtnval = build_task_handle(client=client, node_name=node_name,
                                   response=response,
                                   action="{} vm".format(power))
        return rtnval

    def _get_config(self, *, node_name: str, vmid: int,
                    aspects: AspectsProxmox) -> Dict[str, Any]:
        """
            Retrieve the current QEMU VM config.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param aspects: Behaviour control for the call.

            :returns: The VM config dictionary.
        """
        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu", str(vmid),
                                   "config"])
        response = client.request(method="GET", leaf=leaf, aspects=aspects)
        data = extract_data(response=response, action="get vm config")

        rtnval = data if isinstance(data, dict) else {}
        return rtnval

    def _update_config(self, *, node_name: str, vmid: int,
                       changes: Dict[str, Any],
                       aspects: AspectsProxmox) -> None:
        """
            Apply a config change to a QEMU VM via the config endpoint.

            :param node_name: The node hosting the VM.
            :param vmid: The numeric VM identifier.
            :param changes: The config keys to set (or ``delete``).
            :param aspects: Behaviour control for the call.

            :returns: ``None``.
        """
        client = self.client
        leaf = compose_leaf(parts=["nodes", node_name, "qemu", str(vmid),
                                   "config"])
        response = client.request(method="PUT", leaf=leaf, form_body=changes,
                                  aspects=aspects)
        raise_for_status(response=response, action="update vm config")
        return
