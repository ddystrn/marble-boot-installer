#!/system/bin/sh
# Manual, file-only check; does not run the OTA writer or reboot commands.
set -eu
[ "$#" = 2 ] || { echo "Usage: device-files.sh staging-directory expected-patched-sha256" >&2; exit 1; }
MODDIR=$1
. "$MODDIR/lib.sh"
backup=/data/adb/marble_boot_bakasu_susfs/run-tEBgAQ4C
before_a=$(file_sha256 /dev/block/by-name/boot_a)
before_b=$(file_sha256 /dev/block/by-name/boot_b)
(cd "$MODDIR" && "$BB" sha256sum -c SHA256SUMS >/dev/null)
create_run
cleanup() {
    rm -f "$RUN/boot-input.img" "$RUN/boot-patched.img" "$RUN/SHA256SUMS"
    rmdir "$RUN"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
cp "$backup/boot-input.img" "$RUN/boot-input.img"
repack "$RUN/boot-input.img" "$RUN/boot-patched.img"
[ "$PATCHED_SHA" = "$2" ]
echo "Shared storage repack matches the PC-verified candidate."
"$PACKER" with-images "$RUN/boot-input.img" "$RUN/boot-patched.img" \
    "$MODDIR/payload/kernel" "$MODDIR/payload/stock.config" \
    "$BB" sh -c '
        set -eu
        [ "$ROLLBACK_IMAGE" = /proc/self/fd/7 ]
        [ "$CANDIDATE_IMAGE" = /proc/self/fd/8 ]
        [ "$("$0" sha256sum "$ROLLBACK_IMAGE" | "$0" cut -d " " -f1)" = "$1" ]
        [ "$("$0" sha256sum "$CANDIDATE_IMAGE" | "$0" cut -d " " -f1)" = "$2" ]
        echo "Android BusyBox inherited both verified sealed image descriptors."
    ' "$BB" "$STOCK_SHA" "$PATCHED_SHA"
[ "$(file_sha256 /dev/block/by-name/boot_a)" = "$before_a" ]
[ "$(file_sha256 /dev/block/by-name/boot_b)" = "$before_b" ]
echo "Boot A unchanged: $before_a"
echo "Boot B unchanged: $before_b"
echo "DEVICE_FILE_TEST_PASSED"
