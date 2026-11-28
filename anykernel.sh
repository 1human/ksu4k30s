### AnyKernel3 Ramdisk Mod Script
## osm0sis @ xda-developers
## 为 Redmi K30S / 小米 10T (apollo / apollon) 定制：仅替换内核，保留原 ramdisk 与 dtb

### AnyKernel setup
properties() { '
kernel.string=apollo LineageOS 24.0 + ReSukiSU
do.devicecheck=1
do.modules=0
do.systemless=0
do.cleanup=1
do.cleanuponabort=0
device.name1=apollo
device.name2=apollon
supported.versions=
supported.patchlevels=
supported.vendorpatchlevels=
'; }

## boot files attributes
boot_attributes() {
set_perm_recursive 0 0 755 644 $RAMDISK/*;
set_perm_recursive 0 0 750 750 $RAMDISK/init* $RAMDISK/sbin;
}

# boot shell variables
BLOCK=/dev/block/bootdevice/by-name/boot;
IS_SLOT_DEVICE=0;
RAMDISK_COMPRESSION=auto;
PATCH_VBMETA_FLAG=auto;

# import functions/variables and setup patching - see for reference (DO NOT REMOVE)
. tools/ak3-core.sh;

# boot install (kernel only)
dump_boot;
write_boot;
