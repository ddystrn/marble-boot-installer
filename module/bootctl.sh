#!/system/bin/sh
set -eu
umask 077
MODDIR=$(cd "${0%/*}" && pwd -P)
. "$MODDIR/lib.sh"

[ "$(id -u)" = 0 ] || die "Root is required."
[ "$(getprop ro.product.device)" = marble ] || die "Not a marble device."
[ "$(getprop ro.build.version.sdk)" = 37 ] || die "Android 17 / API 37 is required."
[ -x "$BB" ] || die "BakaSU BusyBox is missing."
case "${1:-}" in
    list-files)
        [ "$#" -le 2 ] || die "Usage: list-files [folder]"
        (cd "$MODDIR" && "$BB" sha256sum -c SHA256SUMS >/dev/null) ||
            die "Module files failed their checksums."
        "$PACKER" list "${2:-/sdcard}"
        exit 0
        ;;
    patch-file) [ "$#" = 2 ] || die "Choose boot.img in the WebUI file picker." ;;
    install-after-ota)
        [ "$#" = 2 ] && [ "$2" = I_UNDERSTAND_BOOT_WRITE ] ||
            die "Explicit boot-write confirmation is required."
        ;;
    reboot-after-ota)
        [ "$#" = 2 ] && [ "$2" = I_UNDERSTAND_REBOOT ] ||
            die "Explicit reboot confirmation is required."
        ;;
    *) die "Usage: list-files [folder] | patch-file boot.img | install-after-ota I_UNDERSTAND_BOOT_WRITE | reboot-after-ota I_UNDERSTAND_REBOOT" ;;
esac

acquire_lock
(cd "$MODDIR" && "$BB" sha256sum -c SHA256SUMS >/dev/null) ||
    die "Module files failed their checksums."
if [ "$1" = reboot-after-ota ]; then
    reboot_after_ota
    exit 0
fi
[ "$1" != install-after-ota ] || rm -f "$DATA/reboot-ready"
# shortcut: keep OTA backup directories for recovery; remove old backups manually after copying to a PC.
create_run
set -C

case "$1" in
    patch-file)
        cleanup_file_work() {
            rc=$?
            trap - EXIT HUP INT TERM
            rm -f -- "$RUN/boot-input.img" "$RUN/boot-patched.img" "$RUN/SHA256SUMS"
            rmdir -- "$RUN" 2>/dev/null || :
            exit "$rc"
        }
        trap cleanup_file_work EXIT
        trap 'exit 1' HUP INT TERM
        input=$2
        [ -f "$input" ] || die "The selected file is missing."
        input_bytes=$("$BB" stat -c %s "$input")
        [ "$input_bytes" -ge 4096 ] && [ "$input_bytes" -le "$IMAGE_BYTES" ] ||
            die "Select a boot image no larger than 192 MiB."
        "$BB" dd if="$input" bs=1048576 count=192 >"$RUN/boot-input.img" 2>/dev/null
        [ "$("$BB" stat -c %s "$RUN/boot-input.img")" = "$input_bytes" ] ||
            die "The selected file changed during copying."
        repack "$RUN/boot-input.img" "$RUN/boot-patched.img"
        saved=$("$PACKER" export "$RUN/boot-patched.img" "$input") ||
            die "Cannot save beside the selected file."
        echo "Patched image: $saved"
        echo "SHA-256: $PATCHED_SHA"
        echo "File patch complete. No partition was written and no reboot was performed."
        ;;
    install-after-ota)
        ota_context
        echo "Recovery backups: $RUN"
        SOURCE_SHA=$(file_sha256 "$SOURCE")
        STOCK_SHA=$(file_sha256 "$TARGET")
        "$BB" dd if="$TARGET" bs=1048576 count=192 >"$RUN/boot-input.img" 2>/dev/null
        "$BB" dd if="$SOURCE" bs=1048576 count=192 >"$RUN/boot-current-backup.img" 2>/dev/null
        [ "$(file_sha256 "$RUN/boot-current-backup.img")" = "$SOURCE_SHA" ] ||
            die "Source-slot backup mismatch."
        [ "$(file_sha256 "$RUN/boot-input.img")" = "$STOCK_SHA" ] || die "Target backup mismatch."
        repack "$RUN/boot-input.img" "$RUN/boot-patched.img"
        printf '%s  boot-current-backup.img\n' "$SOURCE_SHA" >>"$RUN/SHA256SUMS"
        printf 'source=%s\ntarget=%s\nbuild=%s\n' "$SOURCE" "$TARGET" \
            "$(getprop ro.lineage.version)" >"$RUN/ota-context.txt"
        "$BB" sync
        "$PACKER" with-images "$RUN/boot-input.img" "$RUN/boot-patched.img" \
            "$MODDIR/payload/kernel" "$MODDIR/payload/stock.config" \
            "$BB" sh "$MODDIR/flash-ota.sh" "$CURRENT" "$SOURCE_SHA" "$STOCK_SHA" "$PATCHED_SHA"
        record_reboot_ready
        echo "Verified image: $RUN/boot-patched.img"
        echo "SHA-256: $PATCHED_SHA"
        echo "Keep the recovery backups. Use Reboot here or in the updater when ready."
        echo "OTA_INSTALL_VERIFIED"
        ;;
esac
