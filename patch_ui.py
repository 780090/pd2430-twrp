#!/usr/bin/env python3
"""把 xaga 天玑移植的背光方案搬进 ui.rs（构建时应用，兼容 extra 0.3.1 / 上游 0.5.1）"""
import os

def patch(path, subs):
    t = open(path).read()
    for old, new, tag in subs:
        assert old in t, f"{path}: 锚点缺失 [{tag}]"
        t = t.replace(old, new)
    open(path, "w").write(t)
    print(f"{path} patched ({len(subs)} 处)")

ui = "crates/skyward/src/ui.rs"
t = open(ui).read()

# 0) open() 签名：extra 0.3.1 = pub(crate) fn，上游 0.5.1 = 私有 fn
sig_pub = "pub(crate) fn open() -> Result<Self> {"
sig_priv = "fn open() -> Result<Self> {"
if sig_pub in t:
    t = t.replace(sig_pub, "fn open() -> Result<Option<Self>> {", 1)
elif sig_priv in t:
    t = t.replace(sig_priv, "fn open() -> Result<Option<Self>> {", 1)
else:
    raise SystemExit("open() 签名未找到")

# 1) 背光目录选择：回退 LED lcd-backlight + 找不到不致命
old_dir = """        let dir = dirs
            .iter()
            .find(|d| d.file_name().is_some_and(|n| n == "panel0-backlight"))
            .or(dirs.first())
            .ok_or_else(|| anyhow!("no backlight device"))?
            .clone();"""
new_dir = """        let dir = dirs
            .iter()
            .find(|d| d.file_name().is_some_and(|n| n == "panel0-backlight"))
            .or(dirs.first())
            .cloned()
            .or_else(|| {
                // MediaTek's panel backlight is an LED named lcd-backlight.
                let leds = match fs::read_dir("/sys/class/leds") {
                    Ok(listing) => listing.map(|e| e.map(|e| e.path())).collect::<std::io::Result<Vec<_>>>().unwrap_or_default(),
                    Err(_) => Vec::new(),
                };
                leds.into_iter().find(|d| d.file_name().is_some_and(|n| n.to_string_lossy().contains("backlight")))
            });
        let Some(dir) = dir else {
            eprintln!("no backlight device; the panel keeps the light the bootloader gave it");
            return Ok(None);
        };"""
assert old_dir in t, "锚点缺失 [dir]"
t = t.replace(old_dir, new_dir)

# 2) max_brightness 缺失默认 255；normal_max 失败回退
old_top = """        let top = normal_max(read("max_brightness")?)?;
        let level = read("brightness")?;
        Ok(Backlight { path: dir.join("brightness"), top, level })"""
new_top = """        let max = read("max_brightness").unwrap_or(255);
        let top = normal_max(max).unwrap_or(max);
        let level = read("brightness")?;
        Ok(Some(Backlight { path: dir.join("brightness"), top, level }))"""
assert old_top in t, "锚点缺失 [top]"
t = t.replace(old_top, new_top)

# 3) 字段变 Option
assert "    backlight: Backlight," in t, "锚点缺失 [field]"
t = t.replace("    backlight: Backlight,", "    backlight: Option<Backlight>,", 1)

# 4) 亮度检查与显示调用适配 Option
assert "        if self.backlight.level == 0 && panel.is_some() {" in t, "锚点缺失 [level]"
t = t.replace("        if self.backlight.level == 0 && panel.is_some() {",
              "        if self.backlight.as_ref().is_some_and(|b| b.level == 0) && panel.is_some() {", 1)
assert "        self.backlight.show(panel)?;" in t, "锚点缺失 [show]"
t = t.replace("        self.backlight.show(panel)?;",
              "        if let Some(light) = &mut self.backlight { light.show(panel)?; }", 1)

open(ui, "w").write(t)
print("ui.rs patched")

# 6) fstab 路径：0.5.1 只认骁龙 fstab.qcom；vivo/mtk 的真表在 ramdisk
fs = "crates/skyward-block/src/fstab.rs"
ft = open(fs).read()
old_files = 'pub const FILES: [&str; 2] = ["/vendor/etc/fstab.qcom", "/odm/etc/fstab.qcom"];'
new_files = 'pub const FILES: [&str; 4] = ["/vendor/etc/fstab.qcom", "/odm/etc/fstab.qcom", "/first_stage_ramdisk/fstab.mt6989", "/first_stage_ramdisk/fstab.emmc"];'
assert old_files in ft, "fstab.rs: FILES 锚点缺失"
ft = ft.replace(old_files, new_files)
open(fs, "w").write(ft)
print("fstab.rs patched (ramdisk paths)")

# 7) mount_ro_over：目标文件系统缺挂载点目录时不放弃，尽力补建
mo = "crates/skyward-block/src/mount.rs"
mt = open(mo).read()
old_bail = '''        if let Some((home, _)) = parked.moved.iter().find(|(home, _)| !home.is_dir()) {
            let home = home.clone();
            umount(target)?;
            unpark(parked)?;
            bail!("{} has no {} to keep the mount there", device.display(), home.display());
        }
        unpark(parked)?;
        Ok(fs)'''
new_bail = '''        for (home, _) in &parked.moved {
            let _ = fs::create_dir_all(home);
        }
        if let Err(e) = unpark(parked) {
            eprintln!("unpark after covering {}: {e:#}", target.display());
        }
        Ok(fs)'''
assert old_bail in mt, "mount.rs: bail 锚点缺失"
mt = mt.replace(old_bail, new_bail)
open(mo, "w").write(mt)
print("mount.rs patched (create missing homes instead of bail)")

# 8) binder：xaga 同款 binderfs 挂载（vivo 的 recovery 只挂 binderfs 用来重置 data，
#    节点不全 → servicemanager 与 skyward 各说各话）。把 xaga 的 mount() 搬进来。
bd = "crates/skyward-binder/src/driver.rs"
bt = open(bd).read()
old_use = "use anyhow::{bail, ensure, Context, Result};\nuse std::fs::File;"
new_use = "use anyhow::{bail, ensure, Context, Result};\nuse std::ffi::CString;\nuse std::fs::File;"
assert old_use in bt, "binder: use 锚点缺失"
bt = bt.replace(old_use, new_use)
old_hw = 'const HARDWARE: [&str; 2] = ["/dev/hwbinder", "/dev/binderfs/hwbinder"];'
new_hw = old_hw + """

/// Where the binder driver's filesystem is mounted, and the nodes inside it
/// the drivers are reached by.
const BINDERFS: &str = "/dev/binderfs";"""
assert old_hw in bt, "binder: HARDWARE 锚点缺失"
bt = bt.replace(old_hw, new_hw)
old_impl = "impl Binder {"
new_impl = '''/// Mount the binder driver's filesystem where the phone's own init has not,
/// as some recoveries mount it only to reset the data partition; the nodes
/// the programs reach the drivers by are made inside it. A filesystem
/// already mounted is left as it is.
pub fn mount() -> Result<()> {
    std::fs::create_dir_all(BINDERFS).with_context(|| format!("make {BINDERFS}"))?;
    let node = Path::new(BINDERFS).join("binder");
    if !node.exists() {
        let c = |text: &str| CString::new(text).expect("a path has no nul in it");
        let mounted = unsafe { libc::mount(c("binder").as_ptr(), c(BINDERFS).as_ptr(), c("binder").as_ptr(), 0, c("stats=global").as_ptr().cast()) };
        if mounted != 0 {
            let e = std::io::Error::last_os_error();
            if e.raw_os_error() != Some(libc::EBUSY) {
                return Err(e).with_context(|| format!("mount binderfs on {BINDERFS}"));
            }
        }
    }
    for name in ["binder", "hwbinder", "vndbinder"] {
        let node = format!("{BINDERFS}/{name}");
        let target = format!("/dev/{name}");
        if !Path::new(&target).exists() {
            std::os::unix::fs::symlink(&node, &target).with_context(|| format!("point {target} at {node}"))?;
        }
        let _ = std::fs::set_permissions(&node, std::os::unix::fs::PermissionsExt::from_mode(0o666));
    }
    ensure!(Path::new(DEVICE).exists(), "no binder driver at {DEVICE}");
    Ok(())
}

impl Binder {'''
assert old_impl in bt, "binder: impl 锚点缺失"
bt = bt.replace(old_impl, new_impl, 1)
old_open = "    pub fn open() -> Result<Binder> {\n        Binder::on(Path::new(DEVICE), None)\n    }"
new_open = "    pub fn open() -> Result<Binder> {\n        mount()?;\n        Binder::on(Path::new(DEVICE), None)\n    }"
assert old_open in bt, "binder: open 锚点缺失"
bt = bt.replace(old_open, new_open)
old_hw_fn = "    pub fn hardware() -> Result<Binder> {\n        let node = HARDWARE"
new_hw_fn = "    pub fn hardware() -> Result<Binder> {\n        mount()?;\n        let node = HARDWARE"
assert old_hw_fn in bt, "binder: hardware 锚点缺失"
bt = bt.replace(old_hw_fn, new_hw_fn)
open(bd, "w").write(bt)
print("binder driver.rs patched (binderfs mount)")

# 9) parcel 头标记：上游用 RECO（恢复版 libbinder 标记），vivo 的
#    servicemanager 只认系统版 SYST（"Mixing copies of libbinder?" 的根源）
#    xaga 移植版同样改成 SYST。
pl = "crates/skyward-binder/src/parcel.rs"
pt = open(pl).read()
old_head = 'const HEADER: i32 = i32::from_be_bytes(*b"RECO");'
new_head = 'const HEADER: i32 = i32::from_be_bytes(*b"SYST");'
assert old_head in pt, "parcel: HEADER 锚点缺失"
pt = pt.replace(old_head, new_head)
open(pl, "w").write(pt)
print("parcel.rs patched (SYST header)")

# 5) supervise.rs（0.5.1 上游已无此模块）
sv = "crates/skyward/src/supervise.rs"
if os.path.exists(sv):
    patch(sv, [(
        "    let mut light = Backlight::open().ok();",
        "    let mut light = Backlight::open().ok().flatten();",
        "supervise-light")])
else:
    print("supervise.rs 不存在，跳过")
