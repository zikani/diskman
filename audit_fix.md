# DiskMan — Audit Fix Plan

**Audit baseline:** `main` at `f62c27f848f7c7c040c39a5c90974c107465aa6b` (4 Dec 2026)  
**Document status:** Safety-first remediation plan. Do not use this document as proof that physical-disk operations are safe.  
**Scope:** Physical-device discovery, operation routing, destructive confirmation, partition geometry and recovery semantics.

## Executive summary

DiskMan's latest CI run failed in all four matrix jobs at the unit-test step (Windows 3.11 and Linux 3.10/3.11/3.12). The most serious source-level concern is the separation between discovered physical disks and the managed image-backed disk state used by operation lookup. Until that boundary is corrected and tested, physical-disk operations must be considered unsafe or unsupported.

**Immediate release recommendation:** Disable or clearly gate destructive physical-disk operations on platforms where the complete device-to-operation path is not implemented and verified.

## Findings and remediation

### DM-01 — Physical-device discovery and operation lookup use different registries

**Severity:** Critical  
**Primary files:** `core/disk_store.py`, `core/operation_service.py`, `core/operations/partition_ops/`  
**Evidence:** Physical disks are returned through host-device discovery (including `get_all_non_wmi_disks()`), while `_find_disk_and_partition()` searches `managed_disks`. These are not guaranteed to represent the same device set. Partition operations use this lookup to resolve targets.

**Risk:** A real device can be visible in the UI but not resolve to the object required by the operation. Depending on the operation path, this can result in a failed/no-op operation or an incorrect physical-device execution path.

**Fix**
1. Define a single typed device model for image-backed, virtual and physical devices.
2. Give each device a stable identity: platform device path plus hardware/partition identifiers where available.
3. Resolve operation targets through a dedicated device registry, not a private image-state list.
4. Make every operation declare supported device types and platforms.
5. Reject unsupported combinations before showing progress or mutating anything.
6. Return explicit `UNSUPPORTED`, `NOT_FOUND` or `FAILED` results; never report success for a no-op.

**Acceptance tests**
- Discover a mocked physical device and execute every operation against it.
- Verify unsupported operations fail before any subprocess or write call.
- Verify image-backed operations still work.
- Assert a missing target cannot produce a success result.

### DM-02 — Physical-disk confirmation depends on managed-state lookup

**Severity:** Critical  
**Primary file:** `core/operation_service.py`  
**Evidence:** The confirmation gate checks the result of `_find_disk_and_partition()` for an `is_physical` property. If the physical device is not in the managed-state registry, that lookup can return no device and the confirmation check may be skipped.

**Fix**
1. Resolve the target from the canonical host-device registry.
2. Require explicit confirmation for every physical device, not only those represented in managed image state.
3. Bind confirmation to the exact device identity and operation, not a generic boolean.
4. Revalidate device identity immediately before execution.
5. Require a second confirmation for operations that erase partition tables or overwrite sectors.
6. Refuse system/boot devices independently of user confirmation unless a separately designed recovery workflow explicitly supports them.

**Acceptance tests**
- Physical target without confirmation is rejected.
- Physical target with confirmation for a different device is rejected.
- Device path/serial changes between selection and execution are rejected.
- Image-backed virtual disks do not trigger physical-disk confirmation.
- System/boot devices are rejected by independent protection checks.

### DM-03 — Linux partition offsets are inferred instead of read from the partition table

**Severity:** High  
**Primary file:** `core/disk_store.py` — `_discover_lsblk_disks()`  
**Evidence:** The inspected discovery path does not request actual partition start offsets and constructs positions using a running cursor and partition sizes.

**Risk:** Gaps, alignment, reserved areas and non-contiguous partition layouts can be displayed incorrectly.

**Fix**
1. Query actual start and size values in sectors/bytes from `lsblk` or a partition-table parser.
2. Preserve units explicitly and convert with checked integer arithmetic.
3. Represent unknown geometry as unknown rather than inventing an offset.
4. Validate discovered geometry against the disk's reported capacity.

**Acceptance tests**
- Fixtures containing gaps, alignment offsets, extended/logical partitions and GPT metadata.
- Verify all displayed offsets match fixture values exactly.
- Reject overlapping or out-of-bounds partition geometry.

### DM-04 — JSON state snapshots are not physical-disk backups

**Severity:** High  
**Primary file:** `core/disk_store.py` — `save_snapshot()`  
**Evidence:** The inspected snapshot stores application state as JSON; it does not preserve physical disk sectors or partition contents.

**Fix**
1. Rename and document this feature as an application-state snapshot.
2. Do not describe it as a disk backup or rollback.
3. Before destructive operations, require a separate verified backup workflow where recovery is promised.
4. Record operation intent, target identity, preflight results and final status in an audit log.

**Acceptance tests**
- UI and documentation clearly distinguish state snapshot from data backup.
- Failed operations do not claim that disk data can be restored from a JSON snapshot.

### DM-05 — CI is red and the failure cause is not yet documented

**Severity:** High  
**Evidence:** Latest `DiskMan CI` run 4 failed at the unit-test step on all four matrix jobs. Syntax checks and dependency installation completed on Linux before the tests failed.

**Fix**
1. Retrieve and preserve the full pytest output for each matrix job.
2. Identify shared failures versus platform-specific failures.
3. Fix root causes; do not weaken or skip tests to obtain a green badge.
4. Add a CI summary artifact containing failed test names and tracebacks.

**Acceptance tests**
- All supported matrix jobs pass.
- Tests are not conditionally skipped to hide unsupported physical-disk behaviour.
- A separate mocked destructive-operation test suite runs on every platform.

## Mandatory safety architecture

Before enabling real physical-disk writes:

- [ ] Canonical physical-device registry and stable identity.
- [ ] Boot/system-device detection using actual OS mount/device relationships.
- [ ] Explicit target confirmation tied to device identity.
- [ ] Preflight validation immediately before every destructive operation.
- [ ] Checked subprocess exit codes and bounded timeouts.
- [ ] Cancellation semantics that do not leave a half-reported success.
- [ ] Structured operation result with truthful partial-failure states.
- [ ] Tests proving unsupported paths cannot mutate a device.

## Implementation order

1. **P0:** Disable unsafe physical operations until DM-01 and DM-02 are fixed.
2. **P0:** Correct target resolution and confirmation.
3. **P1:** Fix CI failures and establish reliable test reporting.
4. **P1:** Correct Linux partition geometry.
5. **P2:** Clarify snapshot semantics and implement genuine recovery only if the product promises it.

**Audit limitation:** This plan is based on source inspection and the observed CI run. Physical devices were not attached or tested. No real disk operation was executed during the audit.
