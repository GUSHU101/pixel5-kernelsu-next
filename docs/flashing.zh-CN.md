# Pixel 5 用 Windows CMD 刷入 KernelSU Next 33314

适用于 **Pixel 5（`redfin`）、Google 原厂 Android 14 `UP1A.231105.001.B2`、已解锁 Bootloader**。使用标准版 KernelSU Next `33314` 和官方 Manager `33355`（v3.4.2）。该标准镜像已在 Pixel 5 上验证临时启动、正常重启和原厂 boot 恢复。 [真机验证记录](validation.md)

ADB 在 Android 开机时识别手机、安装 APK、重启到 Bootloader。Bootloader 中用 Fastboot 临时启动或写入 boot 分区。下文的命令可直接在 **Windows 命令提示符（CMD）** 中执行。

先备份数据，使用数据线直连电脑，只连接目标 Pixel 5，并关闭模拟器和其他 ADB 连接。Bootloader 仍锁定时，先按 Google 官方流程解锁，确认解锁会清空数据。使用修改版 boot 期间保持解锁。 [Bootloader 解锁说明](https://source.android.com/docs/core/architecture/bootloader/locking_unlocking) · [Android 启动验证](https://source.android.com/docs/security/features/verifiedboot/device-state)

## 1. 下载文件并打开 CMD

1. 在下载目录新建 `Pixel5-33314`，把 Google Windows Platform-Tools 解压到里面的 `platform-tools` 目录。 [Platform-Tools](https://developer.android.com/tools/releases/platform-tools)
2. 从成功的 Actions 运行下载标准版 `pixel5-packed-…` ZIP。将 ZIP 直接解压进 `Pixel5-33314\candidate`。如果产物已过期，在工作流中选 `main`、`build-and-pack` 和 `redfin-up1a-231105-001-b2`，Manager 留空，然后下载新运行的 `pixel5-packed-…`。 [标准版打包运行](https://github.com/GUSHU101/pixel5-kernelsu-next/actions/runs/47353341545) · [运行工作流](https://github.com/GUSHU101/pixel5-kernelsu-next/actions/workflows/pixel5.yml)
3. 下载官方 Manager APK，放在 `Pixel5-33314` 根目录。 [Manager 33355 APK](https://github.com/KernelSU-Next/KernelSU-Next/releases/download/v3.4.2/KernelSU_Next_v3.4.2_33355-release.apk)

目录应如下。保留 Platform-Tools 解压出来的全部文件。

```text
Pixel5-33314/
├── platform-tools/
│   ├── adb.exe
│   └── fastboot.exe
├── candidate/
│   ├── boot-redfin-up1a-231105-001-b2-ksun.img
│   └── stock-boot.img
└── KernelSU_Next_v3.4.2_33355-release.apk
```

在资源管理器打开 `platform-tools` 文件夹，点击地址栏，输入 `cmd` 并回车。后面的命令都在这个 CMD 窗口里运行。先确认两个工具能启动。

```bat
cd
adb version
fastboot --version
```

`cd` 显示的路径应以 `Pixel5-33314\platform-tools` 结尾。后续命令里的 `..\` 指这个目录的上一级。如果 CMD 找不到工具，可先运行 `where adb` 和 `where fastboot` 查看 Windows 找到的文件位置。

如果你下载的是 `release-candidate`，外层 ZIP 里会有 `pixel5-boot-bundle.tar.gz`、`release-verification.json` 和 `SHA256SUMS.txt`。将这三个文件放入 `Pixel5-33314` 根目录，用下面的命令分别校验。 [发布候选包示例](https://github.com/GUSHU101/pixel5-kernelsu-next/actions/runs/47353583161) · [归档验证说明](development.md)

```bat
type "..\SHA256SUMS.txt"
certutil -hashfile "..\pixel5-boot-bundle.tar.gz" SHA256
certutil -hashfile "..\release-verification.json" SHA256
```

两项 SHA-256 分别与清单里的对应值一致后，解压到新的 `candidate` 目录。使用 `pixel5-packed-…` ZIP 的读者直接进入第 2 节。

```bat
mkdir "..\candidate" && tar.exe -xzf "..\pixel5-boot-bundle.tar.gz" -C "..\candidate"
```

## 2. 校验镜像和 APK

在同一个 CMD 窗口运行以下三条命令。对照表格逐项核对，哈希不符或文件缺失时先检查工作目录、解压后是否多套了一层目录，以及下载的是否为标准版。更换过文件时，在刷入前重新核对。 [Microsoft CertUtil 说明](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/certutil#-hashfile)

```bat
certutil -hashfile "..\candidate\boot-redfin-up1a-231105-001-b2-ksun.img" SHA256
certutil -hashfile "..\candidate\stock-boot.img" SHA256
certutil -hashfile "..\KernelSU_Next_v3.4.2_33355-release.apk" SHA256
```

| 文件 | 预期 SHA-256 |
| --- | --- |
| 标准版修改 boot | `271edc58a60b4ed568ec091e6671c9f9e4888b5833a7465b79e940afd1b74517` |
| 原厂 `stock-boot.img` | `e2ce2f175d3443218c2d2a01906719931ad97ec839df8181df47ea780d96f6ea` |
| 官方 Manager 33355 APK | `774a5511f7034a4930e881114e202319cbdc34c5aaaa5c7c6b6d2902364e4c58` |

## 3. 用 ADB 确认手机和槽位

首次使用时，在 **设置 → 关于手机** 连点版本号七次，再到 **设置 → 系统 → 开发者选项** 打开 USB 调试。首次连接时，解锁屏幕并允许这台电脑调试。`adb devices -l` 应只列出目标 Pixel 5，状态为 `device`。记下第一列序列号。 [ADB 连接说明](https://developer.android.com/tools/adb)

```bat
adb devices -l
adb shell getprop ro.product.device
adb shell getprop ro.build.fingerprint
adb shell getprop ro.boot.flash.locked
adb shell getprop ro.boot.slot_suffix
```

| 检查项 | 预期输出 |
| --- | --- |
| 机型 | `redfin` |
| 原厂固件指纹 | `google/redfin/redfin:14/UP1A.231105.001.B2/11260668:user/release-keys` |
| Bootloader 锁定状态 | `0`（已解锁） |
| 当前槽位后缀 | `_a` 或 `_b`，记下这个值 |

如果系统更新已安装并提示重启，先完成更新，再核对固件指纹和槽位。更新可能切换活动槽位。 [Android A/B 更新说明](https://source.android.com/docs/core/ota/ab)

## 4. 临时启动并验证 Manager

上面的检查都通过后，用 ADB 进入 Bootloader。

```bat
adb reboot bootloader
```

等手机出现 Fastboot 界面，再运行下面的命令。`fastboot devices` 应只显示前面记下的手机序列号。确认 `is-userspace: no`、`product: redfin`、`unlocked: yes`。`current-slot` 应与 Android 中记下的槽位一致。 [Android A/B 槽说明](https://source.android.com/docs/core/ota/ab/ab_implement)

```bat
fastboot devices
fastboot getvar is-userspace
fastboot getvar product
fastboot getvar unlocked
fastboot getvar current-slot
```

用这条命令临时启动。它从电脑加载镜像，手机上的 boot 分区会保留原来的内容。

```bat
fastboot boot "..\candidate\boot-redfin-up1a-231105-001-b2-ksun.img"
```

等待 Android 完全开机并解锁屏幕。下方结果应依次显示手机已连接、`1`、`Enforcing`，以及 `CONFIG_KSU=y` 和 `CONFIG_KSU_MANUAL_HOOK=y`。

```bat
adb devices
adb shell getprop sys.boot_completed
adb shell getenforce
adb shell "zcat /proc/config.gz | grep -E '^CONFIG_KSU(=|_MANUAL_HOOK=)'"
```

安装已校验的 Manager APK，看到 `Success` 后在手机上打开 Manager。

```bat
adb install -r "..\KernelSU_Next_v3.4.2_33355-release.apk"
```

首页应显示 **工作中（Working）**、内核 **`33314-5`**、管理器 **v3.4.2（`33355-5`）**、Hook **`Manual`**。如需验证 Root，可在 Manager 中给 **Shell（`com.android.shell`）** 授权，再运行下方命令。看到 `uid=0(root)` 后，可在同一页面撤销授权。 [Manager 兼容性记录](manager-33355.md)

```bat
adb shell "su -c id"
```

临时启动报错、Android 无法开机或 Manager 未显示 `33314-5` 时，在此停下。如果手机还在 Fastboot，执行 `fastboot reboot` 回到原系统排查。只想临时试用且 Android 已启动时，运行 `adb reboot`。确认临时启动和 Manager 检查都成功后，可以继续正式刷入。

## 5. 正式刷入当前槽位

先在临时启动的 Android 中保存设备序列号、固件指纹和 Android 槽位，供恢复时核对。如果已有 `flash-target.txt`，先确认旧记录对应的手机状态，再将它改名保存。

```bat
adb devices -l > "..\flash-target.txt"
adb shell getprop ro.build.fingerprint >> "..\flash-target.txt"
adb shell getprop ro.boot.slot_suffix >> "..\flash-target.txt"
type "..\flash-target.txt"
```

确认记录里只有目标手机、固件指纹与第 3 节相符、槽位为 `_a` 或 `_b`，然后进入 Bootloader。

```bat
adb reboot bootloader
```

等手机进入 Fastboot，重复第 4 节的 Fastboot 检查，再追加记录。Fastboot 序列号应与 ADB 一致，`current-slot` 应与记录中的 Android 槽位一致。若槽位变化，先回到 Android 重新核对。

```bat
fastboot devices >> "..\flash-target.txt"
fastboot getvar current-slot >> "..\flash-target.txt" 2>&1
type "..\flash-target.txt"
```

**只执行对应当前槽位的一组。** `current-slot: a` 对应 `boot_a`，`current-slot: b` 对应 `boot_b`。第一条记录分区名，第二条写入镜像。保留 `flash-target.txt` 和 CMD 的刷入输出，后续恢复会用到。

当前槽位是 **a** 时执行

```bat
echo partition=boot_a>> "..\flash-target.txt"
fastboot flash boot_a "..\candidate\boot-redfin-up1a-231105-001-b2-ksun.img"
```

当前槽位是 **b** 时执行

```bat
echo partition=boot_b>> "..\flash-target.txt"
fastboot flash boot_b "..\candidate\boot-redfin-up1a-231105-001-b2-ksun.img"
```

确认 `Writing 'boot_a' … OKAY` 或 `Writing 'boot_b' … OKAY` 与记录中的分区相符，再重启。只看到 `Sending … OKAY` 时继续等待写入结果。显示 `FAILED` 时保留完整输出，停在 Fastboot 检查错误。

```bat
fastboot reboot
```

手机完全开机后检查以下输出。`sys.boot_completed` 应返回 `1`，槽位应与刷入时一致，SELinux 应显示 `Enforcing`，Manager 应仍显示 **工作中**。

```bat
adb shell getprop sys.boot_completed
adb shell getprop ro.boot.slot_suffix
adb shell getenforce
```

三项检查和 Manager 状态都正常后，用 `adb reboot` 再正常重启一次，并复查同样的结果。

## 6. 刷回原厂 boot

重新从 `platform-tools` 文件夹打开 CMD，先看原有刷入记录并重新校验 `stock-boot.img`。旧版教程写入的是 `flash-target.json`，可改用 `type "..\flash-target.json"` 查看其中的 `serial` 和 `partition`。

```bat
type "..\flash-target.txt"
certutil -hashfile "..\candidate\stock-boot.img" SHA256
```

确认原厂镜像的 SHA-256 与第 2 节一致，刷入记录也属于这台 Pixel 5 的 B2 固件。若期间装过系统更新，先确认要恢复的**原槽位**仍对应 `UP1A.231105.001.B2`。

Android 可以开机时执行 `adb reboot bootloader`。若无法开机，先关机，再同时按住**音量减和电源键**进入 Fastboot。复查第 4 节的模式、机型和解锁状态，并核对序列号。 [Pixel 5 Fastboot 按键](https://source.android.com/docs/setup/reference/fastboot-keys)

**按原刷入记录的 `partition=` 选择恢复命令。** 即使手机已切到另一槽，恢复目标仍是刷入时 `Writing 'boot_a'` 或 `Writing 'boot_b'` 显示的分区。记录缺失或互相矛盾时，先找回刷入时的终端输出。

原刷入分区是 **boot_a** 时执行

```bat
fastboot flash boot_a "..\candidate\stock-boot.img"
```

原刷入分区是 **boot_b** 时执行

```bat
fastboot flash boot_b "..\candidate\stock-boot.img"
```

看到原厂 boot 的 `Writing … OKAY` 后，可以运行 `fastboot reboot` 启动当前活动槽。如果活动槽与恢复分区不同，此次开机验证的是当前活动槽。要验证已恢复的槽，先确认该槽仍对应相同的原厂固件，再按原刷入记录执行 `fastboot set_active a` 或 `fastboot set_active b`。看到 `OKAY` 后执行 `fastboot reboot`。 [Android A/B 槽管理](https://source.android.com/docs/core/ota/ab/ab_implement)

```bat
adb shell getprop sys.boot_completed
adb shell getprop ro.boot.slot_suffix
adb shell getprop ro.build.fingerprint
adb shell "su -c id"
```

确认 `sys.boot_completed` 为 `1`、槽位就是刚恢复的槽、指纹与第 3 节一致，再检查 Manager。如果手机只安装过本教程的 KernelSU，Manager 应显示未安装，上面的 `su` 命令应无法返回 UID 0。Manager APK 可在系统设置里另行卸载。

如果原厂文件丢失，从 Google 获取 Pixel 5 的 `UP1A.231105.001.B2` 工厂 ZIP。在仓库根目录执行下方命令提取并验证镜像，然后把生成的 `stock-boot.img` 复制回 `candidate`。如果刷入记录丢失，从终端日志里找回实际写入的分区，确认后再恢复。 [Google Pixel 工厂镜像](https://developers.google.com/android/images)

```bat
python tools\factory.py --archive "C:\path\to\redfin-up1a.231105.001.b2-factory-4e5a2679.zip" --output-dir verified-stock
```

## 常见问题

| 现象 | 处理办法 |
| --- | --- |
| `adb` 或 `fastboot` 显示找不到命令 | 确认已解压 Windows Platform-Tools，再从包含 `adb.exe` 和 `fastboot.exe` 的目录打开 CMD。 |
| `adb devices` 显示 `unauthorized` | 解锁手机，允许 USB 调试，再运行 `adb devices`。 |
| `adb devices` 显示 `offline` | 解锁屏幕并重新插拔数据线，等状态变成 `device`。 |
| Fastboot 一直显示 `< waiting for any device >` | 用 `Ctrl+C` 结束等待，确认手机已进入 Bootloader，且 `fastboot devices` 能列出正确的序列号，再重试。 |
| ADB 能识别，`fastboot devices` 没输出 | 检查 Windows 设备管理器中的 USB 接口，安装 Google USB 驱动，或换数据线直连电脑。 |
| 显示 `fastbootd` 或 `is-userspace: yes` | 执行 `fastboot reboot bootloader`，再核对 `fastboot getvar is-userspace`。 |
| `adb install -r` 报签名冲突或版本降级 | 先核对手机上已安装的 Manager 来源与版本，备份需保留的数据后再处理。等官方 Manager 正常识别临时启动的内核后再刷入。 |
| 临时启动提示 `boot.img missing cmdline or OS version` | 检查 Fastboot 是否报告 `OKAY`、Android 是否正常开机，以及 Manager 是否识别 `33314-5`。 |
| 正式刷入后无法开机 | 按第 6 节恢复记录中的槽位。 |
| `uname -r` 与原厂相同 | 项目保留原厂内核 release 字符串以兼容 vendor 模块。用 Manager 的 `33314-5` 和运行中的 KSU 配置核对。 |

[Google USB 驱动](https://developer.android.com/studio/run/win-usb)
