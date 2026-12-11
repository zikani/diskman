# DiskMan — Deep Source Audit & Remediation

**Audit scope:** Current main source snapshot; detailed review of device discovery/identity, operation routing, physical-device confirmation, partition geometry, state mutation and operation cancellation.  
**Safety:** No destructive physical-device operation was executed. All validation recommendations require mocked device backends and sparse image fixtures.

## Source evidence reviewed

| File | Blob SHA | Lines | Reviewed areas |
|---|---|---:|---|
| `core/disk_store.py` | `e2e623a293d34b149e00651e3fa609b59a13cb82` | 1243 | host discovery, lsblk geometry, managed registry, target lookup, protection, snapshots, mutation |
| `core/operation_service.py` | `6927246c5b7e30d981f08fbfece4e99d34be0be5` | 472 | preflight guards, operation dispatch, result/mutation reporting |
| `core/disk_engine.py` | current source fetched | 165 | platform facade and removable-target discovery |
| `core/linux_disk_engine.py` | current source fetched | >240 | physical-device detection and geometry primitives (partial range review) |
| `core/windows_disk_engine.py` | current source fetched | >260 | Windows target checks, DiskPart command construction and discovery (partial range review) |
| `core/operations/base_operation.py` | current source fetched | 105 | cancellation/status contract |
| `tests/test_disk_store_and_ops.py`, `tests/test_linux_disk_engine.py`, `tests/test_windows_disk_engine.py` | fetched from main | — | mock/image tests and safety-guard coverage spot-check |

## Confirmed findings

### DM-01 — Physical-device discovery and operation lookup use different registries
**Severity: Critical**  
**Locations:** `core/disk_store.py:503–510, 644–663, 707–721`; `core/operation_service.py:146–171`

`get_all_non_wmi_disks()` returns live physical devices discovered by Windows storage APIs or Linux `lsblk` at disk_store.py 503–510. These discovered objects are not inserted into `_state["managed_disks"]`. However, `_find_disk_and_partition()` at 707–721 searches only that managed list. The destructive-operation preflight at operation_service.py 156–157 asks that managed-only lookup whether the target is physical, and requires `confirm_physical` only when a matching object is found.

**Impact:** A discovered physical target can be visible to the UI while the confirmation lookup returns `None`. The code then does not enforce the explicit physical-confirmation branch. Whether a specific operation reaches a native destructive backend depends on that operation's own target resolution; this mismatch is sufficient to make the central confirmation guarantee unreliable.

**Required fix:** Resolve all target identities through one authoritative typed device registry. Discovery objects must retain stable device identity and `is_physical`/host-protection attributes through operation creation. Fail closed when a target cannot be resolved; do not treat missing metadata as evidence that a target is an image.

**Required tests:** Mock an lsblk physical disk and a Windows PhysicalDrive that are visible but absent from managed image state. Attempt every destructive action without confirmation and assert it is rejected before any backend call. Repeat with stale/disappearing devices and duplicate partition IDs.

### DM-02 — Linux partition offsets are fabricated from partition sizes
**Severity: High**  
**Locations:** `core/disk_store.py:233–242, 254–299`

The `lsblk` projection requests NAME/KNAME/SIZE/TYPE/FSTYPE/LABEL/MODEL/SERIAL/MOUNTPOINT/TRAN/ROTA/PTTYPE at lines 233–235, but not the partition start offset. The code initializes a cursor at 1 MiB and assigns each child's `start_byte` from that cursor at 255–282, then advances by partition size at 284. It calculates unallocated space as total disk size minus the sum of partition sizes at 285–299.

**Impact:** Real disks may contain alignment gaps, reserved regions, extended/logical layouts, metadata areas or partitions whose offsets are not the cumulative sum of preceding sizes. Displayed geometry and any later offset-based operation can target the wrong byte range.

**Required fix:** Request and parse actual `START` (and units) from lsblk or query the kernel partition table. Preserve exact offsets and gaps; never synthesize physical geometry. Validate every partition range against device size and overlap.

**Required tests:** Fixture disks with gaps, non-1-MiB starts, GPT metadata, logical partitions and trailing reserved space. Compare imported offsets with an authoritative fixture.

### DM-03 — Snapshot terminology overstates what is backed up
**Severity: High (data-loss expectation)**  
**Location:** `core/disk_store.py:674–699`

`save_snapshot()` serializes application JSON state, including the managed disk registry, to a timestamped JSON file. It does not copy raw sectors, partition contents or filesystem data. The docstring mentions a “header backup”, but the payload shown is the application state object.

**Impact:** Users may interpret “pre-operation snapshot” as a recoverable disk backup. It cannot restore overwritten sectors or file contents.

**Required fix:** Rename this feature to “operation-state snapshot” unless actual block-level backup is implemented. Explain that it is metadata rollback only. Keep a separate verified backup/restore feature with capacity, consistency and recovery validation.

**Required tests:** Assert snapshot contents contain only metadata and ensure UI/help text never promises file or sector recovery.

### DM-04 — Operation exceptions can leave the active-operation pointer stale
**Severity: High**  
**Locations:** `core/operation_service.py:216–229`

The service sets `self._active_operation = operation` at line 217, calls `operation.execute()` at 218, then clears the pointer at 219. There is no `try/finally` around that call. If `execute()` raises rather than returning an OperationResult, the pointer remains set and the remainder of the queue is abandoned by the exception.

**Impact:** Later cancellation can target an operation that is no longer running; queued operations may stop without structured failure results; UI state may not reconcile.

**Required fix:** Clear active-operation state in `finally`; convert unexpected exceptions into explicit failed operation results; define whether remaining queued operations continue or stop after failure.

**Required tests:** Inject an operation that raises; assert active pointer is cleared, status is failed, subsequent queue policy is respected, and cancellation does not affect a stale operation.

### DM-05 — Operation result can report success while state mutation failed
**Severity: High**  
**Location:** `core/operation_service.py:221–242`

After a native operation returns success, the service calls `apply_operation_mutation()` and stores its boolean in `mutated` (223–229). The result status is still derived only from `operation_result.success` at 232–237. A false mutation result therefore yields a successful operation result with `mutated: false`.

**Impact:** UI and downstream code can report a successful operation while DiskMan's internal model remains stale or inconsistent with the actual disk.

**Required fix:** Define operation success separately from model-sync success. If the native mutation succeeded but state reconciliation failed, return a distinct “completed, reconciliation required” state and force a fresh device scan. Do not silently present it as fully successful.

**Required tests:** Mock successful backend operation with failed state mutation and assert a visible reconciliation-required outcome.

## Additional design risks requiring operation-by-operation reproduction

- The Windows physical-target guard is implemented in `WindowsDiskEngine.is_protected_windows_target`, but every operation must be shown to call it immediately before native execution. A preflight check alone is vulnerable to stale device identity.
- The base operation cancellation contract is cooperative: `BaseOperation.cancel()` sets a flag and status; operations must poll `_check_cancelled()`. Audit each long-running operation for bounded cancellation latency and subprocess termination.
- `get_all_non_wmi_disks()` returns discovered live objects and managed virtual images in one list; the UI must preserve the source/type distinction and must not use display names as unique target identity.

## Priority

1. P0: DM-01 authoritative device identity and fail-closed physical confirmation.
2. P0: DM-02 exact physical geometry.
3. P1: DM-04 exception-safe operation lifecycle.
4. P1: DM-05 truthful operation/reconciliation status.
5. P2: DM-03 accurately name and describe metadata snapshots.

## Audit limitations

The operation registry and high-risk paths are reviewed with exact line evidence. This report does not claim that every partition operation class, every UI action mapping or every platform-native command has been exhaustively line-reviewed. Before enabling real-disk destructive actions, every operation class must be traced from UI action through target resolution to its final native write call and tested with a mocked device.


## Update — current-main source reconciliation (9 Dec 2026)

The audited core files were fetched again from the current default branch. Their blob IDs still match the source evidence used for the original findings:

| File | Current blob SHA | Current lines | Reconciliation |
|---|---|---:|---|
| `core/disk_store.py` | `e2e623a293d34b149e00651e3fa609b59a13cb82` | 1,243 | Unchanged; DM-01/DM-02/DM-03 evidence remains applicable. |
| `core/operation_service.py` | `6927246c5b7e30d981f08fbfece4e99d34be0be5` | 472 | Unchanged; DM-01/DM-04/DM-05 evidence remains applicable. |
| `core/linux_disk_engine.py` | `317880d6c06156aa3c740fd72db8c69c56d37433` | 1,712 | Prior review was partial; the complete backend is not certified by the earlier spot-check. |
| `core/windows_disk_engine.py` | `0b42c61d9da78844e346506cf62b51a7010483d6` | 1,223 | Prior review was partial; destructive Windows command paths still need a dedicated pass. |

The cross-platform engine work introduced in commit `f62c27f848f7c7c040c39a5c90974c107465aa6b` adds the `DiskEngine` facade and Windows physical-disk/VHD/operation handling. The current disk-store and operation-service blobs above are unchanged from the audited snapshot, so the previous confirmed findings have not been invalidated by a later change to those files. The Windows backend is materially larger than the earlier brief line-range review; its presence and tests must not be mistaken for exhaustive safety validation.

### Current risk disposition

- DM-01 (physical-device identity/confirmation), DM-02 (synthesized Linux partition offsets), DM-03 (metadata snapshot semantics), DM-04 (stale active-operation pointer on exception), and DM-05 (success reporting after failed model mutation) remain **open** pending source fixes and regression evidence.
- Do not run destructive operations against real disks to validate these findings. Use mocked platform APIs and sparse image fixtures.
- Before treating the Windows backend as audited, trace every destructive operation from UI target selection through device identity, protection preflight, native command construction, command exit status, and post-operation verification. In particular, test stale/disappearing device identities, system-volume protection, DiskPart failure, short writes, cancellation during subprocess execution, and rollback after partial failure.

**Validation boundary:** This update reconciles current file hashes and line counts; it does not claim a fresh exhaustive line-by-line review of all 1,712 Linux-engine lines or 1,223 Windows-engine lines. No tests or destructive device operations were run for this documentation update.


## Update — pushed commit review (9 Dec 2026, second pass)

**Commit reviewed:** `6c4b40014a6b29bb3cd17c5c1b651bddfec84e38` — `audit: reconcile DiskMan audit with current source snapshot`.

### Commit disposition

- This is documentation-only. It records blob IDs and line counts for the current disk store, operation service, Linux engine and Windows engine; it does not change executable code or close a remediation item.
- The reconciliation explicitly confirms that `core/disk_store.py` and `core/operation_service.py` remain at the audited blob IDs. DM-01 through DM-05 therefore remain applicable.
- The Windows engine is now documented as 1,223 lines and the Linux engine as 1,712 lines, but both were only partially reviewed previously. This commit does not provide an exhaustive destructive-operation trace.

**Disposition:** DM-01 through DM-05 remain open. Treat real physical-disk destructive actions as unsafe for production until target identity/confirmation, exact geometry, exception-safe operation lifecycle and truthful post-operation reconciliation are fixed and tested. Use mocked APIs and sparse images only. No code or tests were run for this documentation-only commit.


## Latest commit re-audit — 9 Dec 2026

**Commit:** `17a715adbb2b1751f285d2c20c80ac98379fd711` — `docs: deepen source audit with line-level evidence`.

### Review

This commit replaces the earlier short remediation summary with a more detailed source audit. It adds line-level evidence for DM-01 through DM-05 and explicitly acknowledges that Linux/Windows engine reviews are partial, not exhaustive. It is documentation-only and does not change runtime behavior or close any finding.

**CI evidence:** The DiskMan CI workflow for this commit failed in all four matrix jobs. The captured Linux run fails `test_host_protection_blocks_destructive_operation_on_root` at `tests/test_disk_store_and_ops.py:46`: the test calls `is_protected_target("Disk0", "C:")` and expects the Windows-style identifiers to identify the host root.

### New finding DM-06 — host-protection test uses Windows identifiers in the cross-platform suite
**Severity: Medium (CI blocker / invalid cross-platform assertion)**  
**Location:** `tests/test_disk_store_and_ops.py:42–47`.

The test is executed on Linux but supplies `Disk0` and `C:`. On Linux, `get_all_non_wmi_disks()` discovers host disks using lsblk and host mount information; the system-root representation is not guaranteed to use those Windows identifiers. Consequently the test does not exercise the actual Linux root device and fails with `protected == False`. The assertion is platform-inaccurate and cannot establish that Linux root protection is broken or safe.

**Required fix:** Make the test platform-aware or inject a deterministic fake host-disk/partition inventory. On Linux, assert protection using the discovered root mount/device identity; on Windows, use the actual Windows system volume representation. Add a negative control for a non-system data disk. Keep destructive backends mocked.

**CI evidence boundary:** The failure is a confirmed test/CI defect. The logs do not prove that the production host-protection implementation is unsafe; they show that this test's Windows-specific fixture is invalid on Linux. Inspect the other matrix job logs after fixing this first failure to identify any additional platform-specific failures.

**Disposition:** DM-06 is confirmed as a test portability issue. DM-01 through DM-05 remain open. Do not use real disks for validation; use mocked APIs and sparse image fixtures. No local tests or destructive operations were run during this review.


## Corrective re-review of merged audit commit and follow-up fixes — 10 Dec 2026

**Merged commit reviewed:** `343604d6f806452c7573ec44e0673ffcf8656eb7` (merge of PR #1 / `auditfixes`).
**Disposition:** That merge only changed this Markdown report. Its remediation table overstated the evidence by treating the presence of regression tests and implementation paths as proof that each defect was fully closed. This section supersedes that table.

### Re-review findings against current code

- **DM-01 — target identity:** `resolve_target()` now searches both managed and discovered devices and detects duplicate partition IDs. However, a mismatched explicit disk+partition pair could fall through to global partition lookup and return a partition belonging to another disk. Fixed in this follow-up: when disk_id resolves, partition lookup is confined to that disk; a miss fails closed.
- **DM-02 — Linux geometry:** lsblk requests START and uses sector-derived byte offsets, but the projection previously suppressed gaps of 1 MiB or less and could mark a boundary-truncated partition as geometry verified. Fixed: every positive inter-partition and trailing gap is represented; first-partition reserved/alignment space is not misclassified as allocatable; out-of-bounds ranges are tagged unverified/truncated; missing START values no longer produce synthetic free-space totals from partition-size sums. Destructive partition-level actions now fail closed for physical partitions with explicitly unverified, overlapping, or truncated geometry.
- **DM-03 — snapshots:** current implementation writes an `operation_state_metadata` JSON state snapshot and explicitly disclaims raw-sector/filesystem capture. It is metadata only, not a backup. This is a terminology/data-expectation mitigation, not recoverability.
- **DM-04 — operation lifecycle:** current `execute_queue()` wraps `operation.execute()` in exception handling and `finally` clears `_active_operation`; queue policy produces failed/skipped outcomes as tested. This does not certify subprocess cancellation for every operation.
- **DM-05 — state reconciliation:** successful native execution with failed model mutation yields `completed_reconciliation_required` and reload/scan. This accurately flags stale model risk, but cannot verify native disk state.
- **DM-06 — host-protection test:** the fixture is now discovery-aware and adds a deterministic Linux root plus negative control. Still require the actual CI matrix result; source review cannot establish CI green.

### New follow-up regression coverage

Added tests for:
1. Preventing explicit `/dev/sda` + `/dev/sdb1` from cross-disk fallback.
2. Blocking destructive partition-level operations on physical partitions whose geometry is explicitly unverified (even with physical confirmation).
3. Preserving sub-MiB partition gaps in lsblk-derived geometry.
4. Refusing to synthesize free-space regions when START data is absent and flagging disk-boundary-truncated ranges.

### Scope — preview server

Remote preview/VNC service and `start_vnc.js` remain deliberately excluded from this development-only follow-up. No preview-server runtime/deployment behavior is changed.

### Validation

Changes were applied through GitHub's repository API. I could not execute the test suite or platform CI in this environment; **tests are added, not claimed passing**. Review CI before merge, and do not test destructive paths against real disks.


## CI failure remediation — PR #3

Reviewed the failing GitHub Actions run (run 19, commit `f3db0e68211e28ef288c08600be8576a09d57317`). Syntax and pylint passed; the unit-test step failed with six assertions across the Linux matrix:

- duplicate display-name lookup returned non-ambiguous: resolver now prefers exact device IDs and explicitly reports duplicate display-name matches as ambiguous;
- lsblk `START` value `63s` was rejected: parser now accepts the sector suffix and converts sectors to bytes;
- legacy `Disk0/C:` host-root alias was unresolved before protection could be reported: this legacy alias now fails closed as protected;
- disk telemetry inherited a global hwmon/thermal-zone temperature (49°C) for a device-specific/nonexistent probe: device-targeted probes now only use that device's sysfs hwmon path; global thermal sensors are reserved for unscoped probes;
- two UI tests assumed hosted CI would have no hardware sensor: their unavailable-state rendering is now tested with an explicit unavailable telemetry fixture, avoiding machine-dependent expectations.

PR #3 adds these fixes and is running the full configured matrix. This entry does not assert green CI; check the Actions result before merging.
