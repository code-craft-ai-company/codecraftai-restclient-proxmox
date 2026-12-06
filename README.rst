=========================================
Code Craft AI Interop - Proxmox VE
=========================================

The ``codecraftai-restclient-proxmox`` package is the venue-specific REST client for Proxmox VE,
an open-source virtualization platform combining KVM virtual machines and LXC containers
under a clustered management plane. Proxmox exposes a REST API on port 8006 with a
ticket-based session scheme; the ``PVEAuthCookie`` ticket and ``CSRFPreventionToken`` are
handled inside this client via ``RestClientBase``'s authentication hook so callers see a
uniform credential-in, calls-out shape.

Highlights
==========

- ``ProxmoxClient`` — a ``RestClientBase`` subclass handling ticket-based session auth and CSRF token management.
- Cluster and inventory enumeration — cluster and node enumeration, network (bridge/VLAN) inspection, and storage pool enumeration.
- Storage content — ``storage.list_storage_content`` (optional ``content`` filter), ``storage.delete_volume`` (the volume id is percent-encoded) and ``storage.upload_iso`` (multipart ``content=iso`` upload from bytes); delete and upload return a ``ProxmoxTaskHandle``, or ``None`` when Proxmox finished without a task.
- Raw VM configuration — ``qemu.get_vm_config``, ``qemu.update_vm_config`` (synchronous ``PUT``) and ``qemu.update_vm_config_async`` (``POST``, returns a task handle or ``None``); values are sent form-encoded in Proxmox wire form.
- VM and container lifecycle — create/clone/start/stop/reboot/destroy for both KVM VMs and LXC containers, plus disk and NIC management and template-based provisioning.
- Firewall and async tasks — firewall rule management, VM firewall options (``firewall.get_vm_firewall_options`` / ``set_vm_firewall_options``), and async-task tracking via the ``UPID`` returned by Proxmox for long-running operations.
- Aspects-driven transport — every behaviour-bearing call accepts ``aspects: AspectsRest = DEFAULT_PROXMOX_ASPECTS``; credentials enter as typed ``ProxmoxApiTokenCredential`` instances from ``codecraftai-credentials``.

Repository Structure
====================

- ``development/`` - Runtime environment scripts.
- ``repository-setup/`` - Repository homing and setup scripts.
- ``source/packages/ccai/restclient/proxmox/`` - Package source code.
- ``source/testroots/testbase/ccai/tests/restclient/proxmox/`` - TestBase test roots.
- ``specs/`` - Requirements, design, and task documentation (Kiro-style).
- ``userguide/`` - Standards, conventions, and documentation.

Environment Setup
=================

When working in a Codex container:

.. code-block:: bash

   ./development/setup-agent-container

For local development:

.. code-block:: bash

   ./repository-setup/rehome-repository
   ./development/setup-environment

Running Tests
=============

.. code-block:: bash

   source .venv/bin/activate
   testbase testing run --root ./source/testroots/testbase --includes=testbase.ccai.tests

Standards and Conventions
=========================

- Naming conventions: ``userguide/10-02-naming-conventions.rst``
- Code organization: ``userguide/10-01-code-organization.rst``
- Coding standards: ``userguide/10-00-coding-standards.rst``

Additional Resources
====================

- User guide entry point: ``userguide/userguide.rst``
