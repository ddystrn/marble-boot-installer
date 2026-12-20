# Marble Boot Installer

**v0.4.5-test — BakaSU driver 35341 (stable v1.0.0) + SUSFS 2.4.0 (December 18 revision), POCO F5 / marble, LineageOS 24 / Android 17.**

A BakaSU module ZIP with a compact, US English WebUI. It does not modify BakaSU
Manager, use Zygisk, install an LKM, run boot services, or reboot automatically.
Installing/updating the ZIP does not flash a boot partition.

The bundled driver matches Manager 35341 (`5a0e8dd6`; official stable tag
`v1.0.0`). It is built from the actual updated BakaSU source, not a
version-number-only patch. Existing SUSFS
configuration, root profiles, HMA data, and Manager/ksud binaries are not replaced.
Updating this helper alone does **not** update the running kernel driver.

For an already completed OTA, use **Choose boot.img** on that ROM's original boot
and handle any flash as a separate deliberate operation. **Install to OTA slot**
is only for the pending, installed-but-not-yet-rebooted OTA described below.
Do not flash an old ROM's boot after updating to a newer ROM.

## Patch file boot.img

1. Install the ZIP from `dist/` in BakaSU Manager. Update the existing module;
   do not uninstall it first.
2. Close and reopen the module's **WebUI**.
3. Select **Choose boot.img** and browse internal shared storage.
4. Select an `.img` file. Patching begins immediately; no partition is written.
5. The result is **`boot-patched.img` in the same folder as the selected file**.
   The module publishes the output only after readback verification.

No fixed Download folder or filename is required. This is an in-module local
file browser, not Android's cloud/document-provider picker. Copy cloud files
to internal storage before selecting them.

Existing `boot-patched.img` files are **never overwritten**. Move or rename
an existing output before running again. Temporary image files are under
`/sdcard/MarbleBootInstaller/` and removed after the file operation.
No original or patched image is created under `/data/adb`.
The old Action shortcut and manual Status feature have been removed.
WebUI commands use BakaSU's asynchronous `spawn` bridge rather than blocking
`exec`. An indeterminate progress indicator stays visible while patching, and
the expandable log receives output as it arrives. No percentage is estimated.

Copy the output to your PC for any separate fastboot test. Keep a known-working
boot image and data backup. Only use an output after the operation reports success.

## Install after OTA

1. Let the LineageOS updater finish installing. **Do not reboot yet.**
2. Open this module's WebUI.
3. Confirm that a working PC recovery image is available.
4. Select **Install to OTA slot** and confirm the boot-write warning.
5. Wait for target readback verification and successful completion.
6. Copy the recovery backups from the displayed `/sdcard/MarbleBootInstaller/run-…/`
   directory to your PC.
7. Select the newly displayed **Reboot** button and confirm, or use the updater.

The button appears only after a verified OTA install exits successfully, never
after a file patch or a failed operation. Before reboot, the backend checks the
current boot ID, pending OTA, source/target slots and both boot hashes again.
The button is not restored after reopening the WebUI; use the updater in that case.

Reboot matches BakaSU's default post-install reboot:
`/system/bin/svc power reboot || /system/bin/reboot`, with no reason argument.
This is a full normal reboot, not a soft reboot or recovery boot. It does not
change the selected slot. The updater already selects the OTA target before
the installer runs.

Sources checked:
- BakaSU [`KsuCli.reboot()`](https://github.com/Baka-SU/BakaSU/blob/548d1dda060ca198823d8808804d01f5209ef4a9/manager/app/src/main/java/org/bakasu/bakasu/data/shell/KsuCli.kt#L511-L525).
- LineageOS 24 Updater [`UpdateActionHandler`](https://github.com/LineageOS/android_packages_apps_Updater/blob/1445c6104ffb33123d4e449a60e3c054ed5a9ee0/app/src/main/java/org/lineageos/updater/updates/action/UpdateActionHandler.kt)
  and [`UpdaterReceiver`](https://github.com/LineageOS/android_packages_apps_Updater/blob/1445c6104ffb33123d4e449a60e3c054ed5a9ee0/app/src/main/java/org/lineageos/updater/UpdaterReceiver.java)
  both call `PowerManager.reboot(null)`, a normal reboot through the same power service.

There is no November 17 date restriction or whole-image SHA-256 allowlist.
No manual checksum comparison is required. The backend automatically checks:

- the current slot, OTA-selected target, successful source slot, post-install
  completion, and unverified snapshot state, using the ROM's boot HAL;
- image structure, boot header, AVB metadata and salted content hash;
- the stock kernel's source release and embedded configuration against the
  bundled BakaSU + SUSFS kernel's baseline;
- ramdisk integrity and known LKM/Magisk markers, to avoid stacking root loaders.

Both boot slots are backed up before writing. The checks are repeated after
preparation. Only the OTA target is written; its full hash is read back.
Write protection is restored to its original state. An already-patched target
is not flashed again.

If writing fails, the module attempts to restore the original target backup.
Power loss, a killed process, storage failure, or an inaccessible bootloader can
still prevent recovery. Device backups do not replace PC/data backups.

No active-slot write, boot-control setter, vbmeta change, snapshot manipulation,
or automatic reboot is performed. Completed/non-pending OTAs are rejected.

## Important compatibility limit

SUSFS 2.4.0 and BakaSU are compiled into the bundled kernel. The module replaces
the kernel; it does **not** compile SUSFS into arbitrary future kernels.

Compatible future builds can be patched without a module update or manual hash
check. If a future OTA changes the kernel source release/configuration, the module
stops before flashing. A matching BakaSU + SUSFS kernel must then be built.
These checks reduce risk; they are not a guarantee that every device function
will work with a future OTA.

Currently supported input: Android 17 boot header v4 without a GKI signature,
an AVB `NONE`/SHA-256 boot descriptor, and newc ramdisks using legacy LZ4, gzip,
or no compression. Gzip ramdisks must contain a single compressed member;
trailing zero padding is allowed, but additional compressed or uncompressed
data is rejected. Signed AVB images are rejected; signing is not silently removed.
The boot partition must be 192 MiB. Never relock the bootloader with a custom image.

## Backups and space

OTA original images, patched images, checksums and recovery context remain under:

```text
/sdcard/MarbleBootInstaller/run-XXXXXXXX/
```

Each directory contains `boot-input.img` (original OTA target),
`boot-current-backup.img` (working source slot), `boot-patched.img`, `SHA256SUMS`,
and `ota-context.txt`. The WebUI log gives the exact backup directory.
Copy these files to your PC and verify their checksums.
Old OTA backups are deliberately not deleted automatically. Remove them manually
after confirming your PC copies. At least 1.5 GiB free on `/sdcard` is required.
File patching also needs enough free space in the selected output folder.

Shared storage must be unlocked and available. Apps with storage access can read,
change or delete these files; do not treat them as private. Before a partition
write, the native helper copies the target original and candidate into sealed
memory files and checks that the candidate is the exact repack of that original
with the bundled kernel. The shell rechecks both sealed hashes and the live slots.
Flash and rollback use those immutable descriptors, not mutable shared paths.
This temporarily needs up to roughly 576 MiB of image memory; failure to prepare
the snapshots stops before any partition write.

`/data/adb/marble_boot_bakasu_susfs/` is used only for the operation lock and a
small verified-reboot receipt, never image files. Backups made by older versions
are left untouched in their original location.

Removing the module does not restore boot images or delete recovery backups.
Do not update/remove the module or close Manager during an operation. A file lock
prevents concurrent patch/install operations.

## Implementation and build

The native helper preserves the selected image's ramdisk, boot settings, AVB
properties, salt and rollback fields. It replaces only the kernel and updates
the affected sizes, offsets and hash. There are no date-specific boot templates.
It uses the existing BakaSU BusyBox SHA-256 implementation, platform zlib, and
the bundled upstream LZ4 safe decoder. It cannot open a block device.

The shell backend alone handles explicit OTA writes, rollback and confirmed reboot. Install-time
checksums include `customize.sh`; runtime checksums exclude that installer-only
file because BakaSU deletes it after installation.

```text
python3 build.py
python3 -m unittest discover -s tests -v
node tests/test_webui.cjs
```

Building requires the existing Android NDK r27c location in `build.py`, host
GCC/G++, and the verified stock/custom kernel artifacts. Their build-time hashes
protect the bundled reference payload; they are not an input allowlist.
The module needs no network connection, Python, or additional APK on the phone.

Source and provenance are in `native/`, `third_party/lz4/`, and
`module/payload/provenance.json`. The LZ4 license is included in the ZIP.
This package is for local testing. Do not redistribute the kernel binary without
the full corresponding modified kernel source, including local compatibility
patches, as required by the kernel license.

## Test boundary

Host tests use temporary regular files, never real partitions. They cover
compatible changed metadata, incompatible kernels, corrupt/malformed images,
idempotence, sibling export without overwrite, file-browser path handling,
locking, write protection, simulated write/readback failures and rollback.
The WebUI test checks asynchronous execution, rendering before bridge entry,
live output, error recovery, duplicate-operation prevention, file selection,
shell quoting and explicit OTA consent.

This is a separate SUSFS 2.4.0 build. The working SUSFS 2.3.0 project and ZIPs
remain in `../marble-boot-installer/`. The module ID and private backup directory
are unchanged: update the installed helper without uninstalling it first.

The asynchronous WebUI fix is retained from v0.2.1, which the user tested
successfully. Kernel sources, the build script, local compatibility patches,
and verification reports are kept in `../marble-susfs-240/`.

Boot testing on the phone and a real after-OTA flash are separate checks.
Passing the host tests does not prove that a new kernel will boot or that a
future ROM is compatible. Use only after reviewing the verification report.

Historical v0.3.0 results: **29 host tests and the asynchronous WebUI mock passed**.
See `verification-v0.3.0.json` and `host-test-results-v0.3.0.txt`. The phone's
boot partitions, checked configuration files, and BRENE binary were unchanged.

### v0.3.1 changes and test boundary

Images now use shared storage; only lock/reboot state stays private. The kernel
payload is unchanged. Tests include complete host-only OTA/file flows, immutable
image snapshots, rollback, stale/changed OTA reboot rejection, BakaSU's reboot
fallback, and WebUI visibility/confirmation/duplicate-operation guards.
The reboot commands are mocked in tests; no actual reboot is part of testing.
v0.3.1 results: **40 host tests and the expanded asynchronous WebUI mock passed**.
The Android file-only test also passed: the new helper reproduced the already
boot-tested November 24 patched image exactly, and BakaSU BusyBox inherited both
sealed image descriptors successfully. Both boot partition hashes were unchanged.
Temporary test files were removed. The installed helper was not replaced.
See `verification-v0.3.1.json`, `webui-test-results-v0.3.1.json`, and
`device-file-test-v0.3.1.txt`. The new WebUI still needs interaction testing in
Manager; a real after-OTA write/reboot with this version has not been tested.

### v0.4.0 driver update

The BakaSU kernel payload moves from 35259 (`548d1dda`) to 35285 (`57b2db60`).
SUSFS stays pinned to 2.4.0. The source/build/verification artifacts are in
`../marble-susfs240-bakasu35285/`, using the official November 24 OTA boot as the
new packaging fixture. The prior working source tree, images, and v0.3.x ZIPs
are retained.

The existing shared-storage backups, immutable flash/rollback images, guarded
slot checks, and BakaSU-style confirmed reboot are unchanged.
HMA-OSS's version mismatch warning alone is not proof of incompatibility.
Boot testing with the new driver is still required before calling it working.

Results: **40 host tests, the WebUI mock, and an Android file-only repack passed**.
The phone's file-only output matches the PC candidate. Both boot partitions were
unchanged. Archive comparison shows only the kernel payload, provenance, version
labels and checksum manifests changed from v0.3.1; the installer safety backend,
native helper and reboot implementation are byte-identical.
See `verification-v0.4.0.json`, `host-test-results-v0.4.0.txt`,
`webui-test-results-v0.4.0.json`, and `device-file-test-v0.4.0.txt`.
The image and ZIP were copied to `/sdcard/` with matching hashes, but neither
the helper nor the new kernel was installed during those file-only tests.

Subsequently, the user authorized a separate fastboot flash: the candidate booted
temporarily, then Boot B was flashed and booted successfully with driver 35285,
SUSFS 2.4.0, and SELinux Enforcing. The full Boot B hash matches the candidate and
Boot A is unchanged. See `../marble-susfs240-bakasu35285/device-verification.json`.
At that flash, the installed helper was still v0.3.1. Update to the current
installer release before the next OTA.

### v0.4.1 gzip ramdisk validation

The helper now rejects nonzero data after the first gzip ramdisk member, including
a second member containing an existing root loader. Embedded kernel configuration
decoding still permits the kernel bytes that follow its gzip stream.

Regression tests cover an extra gzip member, padding followed by another member,
an appended uncompressed archive, unexpected trailing data, and valid single-member
ramdisks with or without zero padding. The rejection test fails on the v0.4.0 helper.
The file-export flow, kernel payload, and OTA/rollback/reboot scripts are unchanged.
Updating this helper does not require flashing the already working kernel again.

Results: **42 host tests and the WebUI mock passed**. The new rejection test was
confirmed to fail on the old helper before the fix. The normal stock repack is
unchanged, and both ZIP checksum manifests verify. The ZIP was copied to
`/sdcard/marble-boot-bakasu-susfs240-v0.4.1-test.zip` with a matching hash.
The helper was not installed or executed on the phone during this update;
no boot partition was written and no reboot was performed.
See `verification-v0.4.1.json`, `host-test-results-v0.4.1.txt`, and
`webui-test-results-v0.4.1.json`.

### v0.4.2 driver update (35293)

The payload updates BakaSU from 35285 (`57b2db60`) to the official 35293 source
(`44011d7bfb16c2a1fce585c4614128b8f10e780b`). The real commit count is 4593;
upstream calculates the driver version as `30000 + 700 + 4593 = 35293`.
This is a rebuilt kernel, not a version-label patch.

SUSFS remains pinned to 2.4.0 (`784ac9e6`). The official LineageOS kernel source,
kernel configuration, common integration, and local SELinux allow-rule guard are
retained. BakaSU's update includes SELinux original-symbol fallback and the
`ksu_advance_original_types` compatibility entry point. The v0.4.1 gzip validation
fix and the existing file-export/OTA/rollback/reboot implementation are unchanged.
Sources, patches, build script, and verification are in
`../marble-susfs240-bakasu35293/`; prior sources, images, and ZIPs are retained.

Results: **44 host tests and the asynchronous WebUI mock passed**. Kernel
verification preserved all **14,609** exported-symbol CRCs, configuration, kernel
release, and common integration. File-only repacks of the November 24 and
December 1 original images preserve their ramdisks and boot settings and pass
idempotence checks. Already patched 35285 inputs remain rejected.

Archive comparison against v0.4.1 shows changes only to the kernel/provenance
payload, version labels, and checksum manifests. The native helper is
byte-identical, so the gzip fix remains intact without changes to file export.

Ready ZIP: `dist/marble-boot-bakasu-susfs240-v0.4.2-test.zip` (20,083,473 bytes).
SHA-256: `563db46dfa36e9daf43545b41700748a9192bb8463edd4e92c55daf882fcf5b8`.
See `verification-v0.4.2.json`, `host-test-results-v0.4.2.txt`, and
`webui-test-results-v0.4.2.json`. The ZIP was not installed or copied to the
phone as part of the build; the separately authorized installation is below.

At build time the new kernel had not been boot-tested on the phone. File-only tests include
the saved December 1 original OTA boot verified during the separate NoMount
diagnosis. Already patched 35285 input remains rejected by the stock-source
check: select the original boot image, not an old rooted image. This build does not install
anything on the phone or activate the new driver. Updating Manager
or the module ZIP alone cannot change the running kernel: that requires a
separate boot-image installation and reboot. The November 24 image is a local
build/test fixture, not an image to flash after moving to a different ROM build.
Do not use the OTA button to upgrade the currently running kernel without a
pending OTA, or perform an untested flash without recovery access.

### Subsequent authorized installation — December 3

Module v0.4.2 was successfully hot-installed. The installed Android helper's
file-only repack matches the December 1 PC candidate, and installed checksums
passed before and after boot testing.

The 35293 kernel booted temporarily with both original boot partitions unchanged,
then only **boot_a** was flashed. Permanent boot succeeded with BakaSU **35293**,
SUSFS **2.4.0**, SELinux **Enforcing**, and NoMount active with a safe completed
boot. HMA's service, Zygisk, and Storage Isolation processes are running.
Full PC boot_a readback matches the candidate; boot_b remains unchanged.
ADB was restored to non-root.

Recovery backups and logs:
`../platform-tools/bakasu35293-install-20261203-000358/`.
Device results: `../marble-susfs240-bakasu35293/device-verification.json`.
Build-time package provenance remains unchanged. A future real OTA through
v0.4.2 and long-term hardware/application behavior have not been tested.

### v0.4.3 BakaSU and SUSFS revision update

BakaSU moves to official commit `8f80c0678b562177ebd96ac7a5b5310e6a21cb72`,
driver **35294** (`30000 + 700 + 4594`), including the preinit runner Clang
target-flag recovery fix. SUSFS remains version **2.4.0**, but its source is now
`6205b1e5c24710b3b07505a2e6984dbba7dcf6a6` (November 28), including the
isolated-process `sus_path` UID-filter fix.

The SUSFS sync commit updates the integration patch for original KernelSU.
BakaSU already has its own SUSFS integration; that original-KernelSU patch is
not blindly applied to this fork. The applied common-kernel change is the
verbatim updated `fs/susfs.c`. Existing local allow-rule recording protection,
kernel configuration, and the official LineageOS source pin are retained.
No installer backend, native helper, file-export, OTA, rollback, or reboot
behavior is changed. The gzip validation fix is retained.

Separate sources and verification:
`../marble-susfs240-bakasu35294/`. Prior boot-tested 35293 sources/images and the
v0.4.2 ZIP are preserved. These are build-time changes only; they do not update
the installed module or running kernel, and no flash/reboot is part of the build.

Results: **45 host tests and the WebUI mock passed**. Kernel verification
preserved all **14,609** exported-symbol CRCs, configuration, kernel release,
common integration, and checked UAPI headers. The exact upstream SUSFS
isolated-process fix was checked against the previous source. File-only repack
and idempotence checks passed for the November 24 and December 1 original OTA
images. Old rooted 35285 and 35293 input images remain rejected.

Ready ZIP: `dist/marble-boot-bakasu-susfs240-v0.4.3-test.zip` (20,083,797 bytes).
SHA-256: `c159faa223c54114245ccd6fa188732f079983c95bbed1b1f9785dcd616950ba`.
Only the kernel/provenance payload, version labels, and checksum manifests
changed from v0.4.2; all installer scripts and the native helper are byte-identical.
See `verification-v0.4.3.json`, `host-test-results-v0.4.3.txt`, and
`webui-test-results-v0.4.3.json`. At build time this release had not been copied
to or installed on the phone, and its kernel had not been boot-tested.

### Subsequent v0.4.3 installation — December 3

The user authorized installation. Module v0.4.3 was hot-installed and its
checksums and Android file-only repack passed. The 35294 candidate booted
temporarily before **only boot_a** was flashed. Permanent boot succeeded with
BakaSU **35294**, SUSFS **2.4.0** from `6205b1e5`, SELinux **Enforcing**, and
NoMount active with a safe completed boot.

Full boot_a readback matches the verified candidate; boot_b remains unchanged.
HMA's service and Zygisk/Storage Isolation processes are running. ADB was
restored to non-root. Recovery images and logs:
`../platform-tools/bakasu35294-install-20261203-084913/`.
Device results: `../marble-susfs240-bakasu35294/device-verification.json`.
Build-time provenance remains unchanged. Long-term behavior, isolated-process
behavior, and a future real OTA through v0.4.3 remain untested.

### v0.4.4 BakaSU 35306 / December 8 SUSFS revision

BakaSU is pinned to `ed3c98302882e9e47b03e71586962d9dd4d151ec`; real history
count 4606 gives driver version `30000 + 700 + 4606 = 35306`.
SUSFS remains version **2.4.0**, with source updated to
`b171b24ba026cd9e66f7f99b7ea4852d1bf9c916` (December 8).

The latest SUSFS common patch applies cleanly to the existing official LineageOS
source pin. Besides the updated `fs/susfs.c`, tracked common changes versus 35294
are limited to `kernel/kallsyms.c`, `scripts/kallsyms.c`, and
`scripts/link-vmlinux.sh`: upstream now filters selected symbol names at build
time instead of filtering their runtime display. SELinux type hash entries
also gain explicit type-value comparisons and allowed-rule hashing is updated.
The original-KernelSU integration patch is not blindly applied to BakaSU;
its sucompat init path already uses the non-refcounting `current_cred()`.

The previous configuration, source release, UAPI headers, driver wiring, local
allow-rule recording guard, native helper, gzip fix, file export, OTA writer,
rollback, and reboot behavior are retained. The symbol-filter self-check tests
selected root-related names and preservation of `noop_llseek` and
`delayed_work_timer_fn`; this is not a guarantee that every external module's
internal-symbol lookup remains compatible. Separate device testing is required.

Sources and verification are separate in `../marble-susfs240-bakasu35306/`.
The working 35294 sources/images and v0.4.3 ZIP remain intact. Building this
release does not install a Manager APK/module or change/reboot the phone.

Results: **46 host tests and the WebUI mock passed**. Kernel verification
preserved all **14,609** exported-symbol CRCs, configuration, kernel release,
and checked UAPI headers. The latest full SUSFS patch, type-value comparisons,
and four symbol-filter cases were verified. Repack/AVB/idempotence checks passed
for the saved original November 24 and December 1 images.

Ready ZIP: `dist/marble-boot-bakasu-susfs240-v0.4.4-test.zip` (20,077,386 bytes).
SHA-256: `b72255fe3f6f7f277c184883e05f1ebbe6e1f157e39b5d2192a9443cce0b6f9d`.
Only payload/provenance, version labels, and checksum manifests changed in the
archive; the native helper and installer scripts remain byte-identical.
See `verification-v0.4.4.json`, `host-test-results-v0.4.4.txt`, and
`webui-test-results-v0.4.4.json`. No installation or kernel boot test was performed
as part of the build. A subsequent module-only installation request was blocked
because `adb.exe devices -l` listed no device; no flash or reboot was attempted.

### Subsequent v0.4.4 module-only installation — December 9

The user pointed to Klink's existing container/WSL ADB connection. The correct
physical serial was verified and v0.4.4 was successfully hot-installed through
that connection. All installed runtime checksums and the bundled kernel hash
match the PC package. The prior module was backed up to the laptop.

The running kernel remains **35294**: boot ID and both boot hashes are unchanged.
No phone reboot or partition write occurred. NoMount remains active and SELinux
is Enforcing. Existing Klink/ADB server, privilege, and container settings were
preserved. Driver 35306 and its newer SUSFS revision are bundled but not active.
See `device-module-install-v0.4.4.json` and
`../platform-tools/marble-module-v044-klink-20261209-172854/`.

### v0.4.5 BakaSU 35341 stable / December 18 SUSFS revision

BakaSU is pinned to the official stable tag `v1.0.0`, commit
`5a0e8dd6cbfe62690d8060a3c3e98d35fe686eac` (December 19). Real history count
4641 gives `30000 + 700 + 4641 = 35341`; main/beta 35348 is not used.
SUSFS remains version **2.4.0**, updated to
`6f9968f20f0afa11a21f40ed159262c3b3881c73` (December 18).

The latest SUSFS common patch applies cleanly. Tracked common changes versus
35306 are limited to `scripts/kallsyms.c`; `fs/susfs.c` is copied from the new
SUSFS pin, and SUSFS headers remain unchanged. BakaSU 35341 adds UID-policy
snapshot/event UAPI, SELinux symbol resolution and LOAD_POLICY permission
handling, tracepoint marker and file-wrapper changes, and ksud rescue/version
changes. The earlier claim that BakaSU UAPI was unchanged therefore no longer
applies; the checked BakaSU UAPI matches the pinned source. The
original-KernelSU integration patch is not blindly applied to BakaSU; its
sucompat init path still uses non-refcounting `current_cred()`. The local
`effect == AVTAB_ALLOWED` guard, driver wiring, native helper, gzip fix, file
export, OTA writer, rollback, and reboot behavior are retained. `olddefconfig`
only drops the obsolete `CONFIG_KSU_TOOLKIT_SUPPORT` option removed upstream.
The upstream SUSFS seccomp 6.6 WARN fix is not claimed for this 5.10 kernel.

The prior 35306 compiled output was no longer available, so verification
checked the unchanged 14,609-symbol exported count and unchanged exported API
paths rather than diffing every CRC against an old symvers file. Kernel
release, configuration apart from the removed obsolete option, and checked
SUSFS headers are preserved. Symbol-filter cases and type-value/collision
checks pass. Repack/AVB/idempotence checks pass for original November 24 and
December 1 images, and older patched images are rejected.

Sources and verification are separate in `../marble-susfs240-bakasu35341/`.
The 35306/35294 sources, images, and prior ZIPs remain intact. Building does
not install a module or change/reboot the phone.

Results: **47 host tests and the WebUI mock passed**. Ready ZIP:
`dist/marble-boot-bakasu-susfs240-v0.4.5-test.zip` (20,080,390 bytes).
SHA-256: `1173360ca4b196d241d39fdafcab71038a3fd5b67ba82a9cbfb64dc6c59cd59`.
Only payload/provenance, version labels, and checksum manifests changed from
v0.4.4; the native helper and installer scripts remain byte-identical.
See `verification-v0.4.5.json`, `host-test-results-v0.4.5.txt`, and
`webui-test-results-v0.4.5.json`. No installation or kernel boot test of 35341
was performed. The v0.4.4 module was hot-installed while 35294 was running; the
user later booted after using the 35306 OTA payload, but assistant verification
of that boot's driver/partition hashes was not recorded.

### Subsequent v0.4.5 module-only installation — December 21

The user connected the phone over USB ADB and authorized module-only
installation. Serial `b183e829` was verified; ROM is
`24.0-20261208-NIGHTLY-marble`, slot `_b`, SELinux Enforcing. The prior
installed v0.4.4 module was backed up and its checksums verified. The new ZIP
was pushed to `/sdcard/marble-boot-bakasu-susfs240-v0.4.5-test.zip` with
matching SHA-256 and installed with `ksud module install`; BakaSU reported
successful hot installation with no reboot required.

Installed v0.4.5/versionCode 12 and all runtime checksums match the PC package,
including kernel hash `fc71f8c6...`. Boot ID and both boot-partition hashes are
unchanged before/after; no flash or reboot occurred. USB ADB initially was
`uid=2000`; `adb root` was used temporarily for installation and `adb unroot`
restored `uid=2000` afterward. The adbd restart moved the existing Klink TCP
endpoint from `41403` to `43405`; the container/config was not changed.

The running kernel remains the previously booted BakaSU 35306 build; the new
module bundles 35341 for later use. Evidence is in
`device-module-install-v0.4.5.json` and
`../platform-tools/marble-module-v045-usb-20261221-004428/`.

The boot installer does not replace BRENE, its `ksu_susfs` binary, persisted
SUSFS configuration, root profiles, or Storage Isolation rules. The optional
upstream 2.4.0 CLI in the kernel artifact directory is not installed automatically.
