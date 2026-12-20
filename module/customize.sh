[ "${KSU:-false}" = true ] || abort "BakaSU/KernelSU Manager is required."
[ "$(getprop ro.product.device)" = marble ] || abort "Only POCO F5 / marble is supported."
[ "$ARCH" = arm64 ] || abort "Only arm64 is supported."
[ "$API" = 37 ] || abort "Only Android 17 / API 37 is supported."
(cd "$MODPATH" && /data/adb/ksu/bin/busybox sha256sum -c INSTALL_SHA256SUMS) ||
    abort "Module checksum verification failed."
set_perm_recursive "$MODPATH" 0 0 0755 0644
set_perm "$MODPATH/bootctl.sh" 0 0 0755
set_perm "$MODPATH/flash-ota.sh" 0 0 0755
set_perm "$MODPATH/bin/boot-image" 0 0 0755
if [ "${KSU_HAS_HOT_INSTALL:-false}" = true ]; then
    export MODULE_HOT_INSTALL_REQUEST=true
fi
ui_print "Installed helper only. No boot partition has been changed."
ui_print "WebUI: choose a boot image or explicitly confirm an after-OTA install."
ui_print "Patched files are saved beside the selected image."
ui_print "OTA images and recovery backups are saved in /sdcard/MarbleBootInstaller/."
ui_print "Kernel compatibility and image integrity are checked automatically."
ui_print "If a reboot is required, activate this helper BEFORE starting an OTA."
