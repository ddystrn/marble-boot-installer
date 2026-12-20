# Sourced by bootctl.sh; no operation runs merely by sourcing this file.
BB=/data/adb/ksu/bin/busybox
DATA=/data/adb/marble_boot_bakasu_susfs
SHARED_ROOT=/sdcard
STORAGE=$SHARED_ROOT/MarbleBootInstaller
BOOT_ID=/proc/sys/kernel/random/boot_id
POWER=/system/bin/svc
REBOOT=/system/bin/reboot
BOOTDIR=/dev/block/by-name
SERVICE=/system/bin/service
SNAPSHOT=/system/bin/snapshotctl
POSTINSTALL=/data/misc/update_engine/prefs/post-install-succeeded
IMAGE_BYTES=201326592
PACKER="$MODDIR/bin/boot-image"

die() {
    echo "ERROR: $*" >&2
    exit 1
}

file_sha256() {
    "$BB" sha256sum "$1" | "$BB" cut -d ' ' -f1
}

acquire_lock() {
    [ ! -L "$DATA" ] || die "Refusing a symlinked work directory."
    mkdir -p "$DATA"
    chmod 700 "$DATA"
    exec 9>"$DATA/.lock"
    "$BB" flock -n 9 || die "Another operation is running; wait for it to finish."
}

create_run() {
    [ -d "$SHARED_ROOT" ] || die "Unlock shared storage before continuing."
    [ ! -L "$STORAGE" ] || die "Refusing a symlinked backup directory."
    mkdir -p "$STORAGE"
    [ "$(readlink -f "$STORAGE")" = "$(readlink -f "$SHARED_ROOT")/MarbleBootInstaller" ] ||
        die "Backup directory must be on internal shared storage."
    free_kb=$("$BB" df -Pk "$STORAGE" | "$BB" awk 'END {print $4}')
    case "$free_kb" in ''|*[!0-9]*) die "Cannot determine free space." ;; esac
    [ "$free_kb" -ge 1572864 ] || die "At least 1.5 GiB free on /sdcard is required."
    RUN=$("$BB" mktemp -d "$STORAGE/run-XXXXXXXX")
}

repack() {
    local input="$1" output="$2"
    [ ! -e "$output" ] && [ ! -L "$output" ] || die "Output already exists."
    "$PACKER" patch "$input" "$MODDIR/payload/kernel" "$MODDIR/payload/stock.config" "$output" ||
        die "Boot image validation/repacking failed; nothing will be flashed."
    [ "$("$BB" stat -c %s "$output")" = "$IMAGE_BYTES" ] || die "Output size mismatch."
    STOCK_SHA=$(file_sha256 "$input")
    PATCHED_SHA=$(file_sha256 "$output")
    printf '%s  boot-input.img\n%s  boot-patched.img\n' "$STOCK_SHA" "$PATCHED_SHA" \
        >"${output%/*}/SHA256SUMS"
}

boot_value() {
    raw=$("$SERVICE" call android.hardware.boot.IBootControl/default "$@") ||
        die "Cannot read boot-control HAL."
    parsed=$(printf '%s\n' "$raw" | "$BB" sed -n \
        's/.*Parcel([[:space:]]*00000000[[:space:]]\{1,\}\([0-9a-fA-F]\{8\}\).*/\1/p')
    case "$parsed" in
        00000000) echo 0 ;;
        00000001) echo 1 ;;
        00000002) echo 2 ;;
        *) die "Unexpected boot-control reply; refusing to guess." ;;
    esac
}

ota_context() {
    [ "$(getprop ro.product.device)" = marble ] || die "Not marble."
    case "$(getprop ro.lineage.version)" in
        24.*-marble) ;;
        *) die "LineageOS 24 for marble is required." ;;
    esac
    CURRENT=$(boot_value 2)
    [ "$(boot_value 3)" = 2 ] || die "Expected two boot slots."
    case "$CURRENT" in
        0) suffix=_a; target_slot=1; SOURCE="$BOOTDIR/boot_a"; TARGET="$BOOTDIR/boot_b" ;;
        1) suffix=_b; target_slot=0; SOURCE="$BOOTDIR/boot_b"; TARGET="$BOOTDIR/boot_a" ;;
        *) die "Unknown current slot." ;;
    esac
    [ "$(getprop ro.boot.slot_suffix)" = "$suffix" ] || die "Slot sources disagree."
    [ "$(boot_value 1)" = "$target_slot" ] || die "OTA has not selected the other slot."
    [ "$(boot_value 6 i32 "$target_slot")" = 1 ] || die "Target is not bootable."
    [ "$(boot_value 7 i32 "$CURRENT")" = 1 ] || die "Current slot is not successful."
    [ "$(boot_value 4)" = 0 ] || die "Unexpected merge state."
    [ "$(cat "$POSTINSTALL")" = true ] || die "OTA post-install is not complete."
    snapshot=$("$SNAPSHOT" dump) || die "Cannot inspect OTA snapshots."
    printf '%s\n' "$snapshot" | "$BB" grep -qx 'Update state: unverified' ||
        die "No pending, unverified OTA; no partition will be written."
    printf '%s\n' "$snapshot" | "$BB" grep -qx "Current slot: $suffix" ||
        die "Snapshot slot mismatch."
    printf '%s\n' "$snapshot" | "$BB" grep -qx 'Boot indicator: booting from source slot' ||
        die "Not running the OTA source slot."
    for partition in "$SOURCE" "$TARGET"; do
        [ "$("$BB" blockdev --getsize64 "$partition")" = "$IMAGE_BYTES" ] ||
            die "Unexpected partition size."
    done
}

verify_prepared_target() {
    [ "$CURRENT" = "$expected_current" ] || die "Slot changed during preparation."
    [ "$(file_sha256 "$SOURCE")" = "$SOURCE_SHA" ] || die "Source boot changed."
    [ "$(file_sha256 "$TARGET")" = "$STOCK_SHA" ] || die "Target boot changed."
}

flash_target() {
    original_ro=$("$BB" blockdev --getro "$TARGET")
    case "$original_ro" in 0|1) ;; *) die "Unknown target write protection." ;; esac
    [ "$(file_sha256 "$ROLLBACK_IMAGE")" = "$STOCK_SHA" ] || die "Bad rollback backup."
    [ "$(file_sha256 "$CANDIDATE_IMAGE")" = "$PATCHED_SHA" ] || die "Bad candidate."
    if [ "$STOCK_SHA" = "$PATCHED_SHA" ]; then
        [ "$(file_sha256 "$TARGET")" = "$PATCHED_SHA" ] || die "Target boot changed."
        echo "OTA target is already patched. No partition was written."
        return
    fi
    started=0
    verified=0
    finish_flash() {
        rc=$?
        trap - EXIT HUP INT TERM
        if [ "$started" = 1 ] && [ "$verified" = 0 ]; then
            echo "Write failed; restoring the original target boot." >&2
            if "$BB" dd if="$ROLLBACK_IMAGE" of="$TARGET" bs=1048576 &&
                "$BB" sync && [ "$(file_sha256 "$TARGET")" = "$STOCK_SHA" ]; then
                echo "ROLLBACK_VERIFIED"
            else
                echo "ROLLBACK_FAILED: DO NOT REBOOT. Recover from PC." >&2
                rc=1
            fi
        fi
        if [ "$original_ro" = 1 ]; then
            "$BB" blockdev --setro "$TARGET" || rc=1
        fi
        [ "$("$BB" blockdev --getro "$TARGET")" = "$original_ro" ] || rc=1
        exit "$rc"
    }
    trap finish_flash EXIT
    trap 'exit 1' HUP INT TERM
    "$BB" blockdev --setrw "$TARGET"
    [ "$("$BB" blockdev --getro "$TARGET")" = 0 ] || die "Target is still read-only."
    started=1
    "$BB" dd if="$CANDIDATE_IMAGE" of="$TARGET" bs=1048576
    "$BB" sync
    [ "$(file_sha256 "$TARGET")" = "$PATCHED_SHA" ] || die "Partition readback failed."
    verified=1
    [ "$(file_sha256 "$SOURCE")" = "$SOURCE_SHA" ] || die "Source boot changed; do not reboot."
    echo "TARGET_BOOT_VERIFIED: $TARGET"
    echo "No slot setters, vbmeta changes, snapshot changes or reboot were performed."
}

record_reboot_ready() {
    ready=$("$BB" mktemp "$DATA/reboot-XXXXXXXX")
    printf '%s\n%s\n%s\n%s\n' "$(cat "$BOOT_ID")" "$CURRENT" "$SOURCE_SHA" "$PATCHED_SHA" >|"$ready"
    mv -f "$ready" "$DATA/reboot-ready"
}

reboot_after_ota() {
    [ -f "$DATA/reboot-ready" ] || die "No verified OTA install is ready to reboot."
    {
        read -r ready_boot
        read -r ready_current
        read -r ready_source
        read -r ready_target
    } <"$DATA/reboot-ready"
    [ "$ready_boot" = "$(cat "$BOOT_ID")" ] || die "The device has already rebooted."
    ota_context
    [ "$CURRENT" = "$ready_current" ] || die "Slot changed after installation."
    [ "$(file_sha256 "$SOURCE")" = "$ready_source" ] || die "Source boot changed."
    [ "$(file_sha256 "$TARGET")" = "$ready_target" ] || die "OTA boot changed; do not reboot."
    "$BB" sync
    # Match BakaSU KsuCli.reboot() with its default, empty reason.
    "$POWER" power reboot || "$REBOOT"
}
