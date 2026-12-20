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

## Release v0.4.5 — BakaSU 35341 stable / December 18 SUSFS revision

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
