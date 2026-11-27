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

# 6) fstab 路径：0.5.1 只认骁龙 fstab.qcom，加 MTK/vivo 命名
fs = "crates/skyward-block/src/fstab.rs"
ft = open(fs).read()
old_files = 'pub const FILES: [&str; 2] = ["/vendor/etc/fstab.qcom", "/odm/etc/fstab.qcom"];'
new_files = 'pub const FILES: [&str; 6] = ["/vendor/etc/fstab.qcom", "/odm/etc/fstab.qcom", "/vendor/etc/fstab.mt6989", "/vendor/etc/fstab.emmc", "/vendor/etc/fstab.enableswap", "/vendor/etc/fstab.postinstall"];'
assert old_files in ft, "fstab.rs: FILES 锚点缺失"
ft = ft.replace(old_files, new_files)
open(fs, "w").write(ft)
print("fstab.rs patched (MTK/vivo paths)")

# 5) supervise.rs（0.5.1 上游已无此模块）
sv = "crates/skyward/src/supervise.rs"
if os.path.exists(sv):
    patch(sv, [(
        "    let mut light = Backlight::open().ok();",
        "    let mut light = Backlight::open().ok().flatten();",
        "supervise-light")])
else:
    print("supervise.rs 不存在，跳过")
