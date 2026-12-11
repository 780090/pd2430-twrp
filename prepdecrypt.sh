#!/system/bin/sh
# PD2430 recovery 解密准备：挂 persist，通知 crypto ready
mkdir -p /mnt/vendor/persist
mount -t ext4 /dev/block/by-name/persist /mnt/vendor/persist
mkdir -p /mnt/vendor/persist/mcRegistry
sleep 0.5
setprop crypto.ready 1
echo done
