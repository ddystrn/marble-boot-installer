#!/system/bin/sh
set -eu
MODDIR=$(cd "${0%/*}" && pwd -P)
. "$MODDIR/lib.sh"
# Only the native launcher supplies sealed, immutable image descriptors.
[ "${ROLLBACK_IMAGE:-}" = /proc/self/fd/7 ] &&
    [ "${CANDIDATE_IMAGE:-}" = /proc/self/fd/8 ] || die "Sealed images are required."
expected_current=$1
SOURCE_SHA=$2
STOCK_SHA=$3
PATCHED_SHA=$4
ota_context
verify_prepared_target
flash_target
