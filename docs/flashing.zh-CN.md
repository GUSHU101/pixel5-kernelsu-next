# Pixel 5 用 Windows CMD 刷入 KernelSU Next 33314

本教程适用于 **Pixel 5（`redfin`）、Google 原厂 Android 14 `UP1A.231105.001.B2`、已解锁 Bootloader**。使用标准版 KernelSU Next `33314`（上游 `465490a`）和官方 Manager `33355`（v3.4.2）。这个标准版候选镜像已在一台 Pixel 5 上验证临时启动、三次正常开机和原厂 boot 恢复。 [真机验证记录](validation.md)

按 **Win + R**，输入 `cmd /d /v:off` 并回车，在同一个「命令提示符」窗口按小节操作。手机在 Android 系统中时用 `adb.exe`，进入 Bootloader 后用 `fastboot.exe`。先备份照片、文件和应用数据，使用可靠的数据线直连电脑。正式刷入只写当前槽位的 boot 分区，请保留原厂镜像和刷入记录。修改后的镜像使用 AVB 测试签名，使用期间应保持 Bootloader 解锁。 [Android 启动验证与设备状态](https://source.android.com/docs/security/features/verifiedboot/device-state)

按命令块逐段粘贴到 CMD，保留 `for /f` 命令中的单个 `%`。遇到 `set /p` 提示，先输入要求的值并回车，再粘贴下一段。

如果 Bootloader 仍锁定，请先备份并按 Google 官方流程解锁。**确认解锁会清空手机数据**。解锁完成后重新进入系统，设置 USB 调试，再核对本教程要求的固件版本。若设备的 OEM 解锁选项不可用，请先确认该手机能否按官方流程解锁。 [Google 的 Bootloader 解锁说明](https://source.android.com/docs/core/architecture/bootloader/locking_unlocking)

## 1. 下载工具和文件

在下载目录新建 `Pixel5-33314` 文件夹。将 Google Windows Platform-Tools 解压到其中的 `platform-tools` 子目录，确认里面有 `adb.exe` 和 `fastboot.exe`。Windows 识别不到 USB 接口时可安装 Google USB 驱动。 [Platform-Tools](https://developer.android.com/tools/releases/platform-tools) · [Google USB 驱动](https://developer.android.com/studio/run/win-usb)

登录 GitHub 后，可以下载已验证的 `release-candidate-attempt-2`，把外层 ZIP 里的三个文件放入 `Pixel5-33314`。再把官方 Manager APK 下载到同一目录。 [标准版候选包](https://github.com/GUSHU101/pixel5-kernelsu-next/actions/runs/47217035531/artifacts/15777828757) · [Manager 33355 APK](https://github.com/KernelSU-Next/KernelSU-Next/releases/download/v3.4.2/KernelSU_Next_v3.4.2_33355-release.apk)

```text
Pixel5-33314/
├── platform-tools/
│   ├── adb.exe
│   └── fastboot.exe
├── pixel5-boot-bundle.tar.gz
├── release-verification.json
├── SHA256SUMS.txt
└── KernelSU_Next_v3.4.2_33355-release.apk
```

也可以直接用 Actions 的 `pixel5-packed-…` ZIP。已有运行的产物过期时，在 **Pixel 5 KernelSU Next → Run workflow** 选择 `main`、`build-and-pack` 和标准配置 `redfin-up1a-231105-001-b2`，Manager 留空使用 `33355`。运行成功后将打包 ZIP 解压到 `Pixel5-33314\candidate`，确保两个 `.img` 文件直接在 `candidate` 内。接下来执行第 2 节的 CMD 设置，再做「核对两个镜像和 APK」。 [统一工作流](https://github.com/GUSHU101/pixel5-kernelsu-next/actions/workflows/pixel5.yml)

## 2. 校验候选包和恢复文件

如果文件放在其他位置，把第一行改成实际目录。路径里有空格时，保留所有双引号。两条版本命令都应正常输出。

```bat
set "KIT=%USERPROFILE%\Downloads\Pixel5-33314"
cd /d "%KIT%"
set "ADB=%KIT%\platform-tools\adb.exe"
set "FASTBOOT=%KIT%\platform-tools\fastboot.exe"
set "PATCHED=%KIT%\candidate\boot-redfin-up1a-231105-001-b2-ksun.img"
set "STOCK=%KIT%\candidate\stock-boot.img"
set "APK=%KIT%\KernelSU_Next_v3.4.2_33355-release.apk"
set "RECORD=%KIT%\flash-target.json"
set "PATCHED_SHA=271edc58a60b4ed568ec091e6671c9f9e4888b5833a7465b79e940afd1b74517"
set "STOCK_SHA=e2ce2f175d3443218c2d2a01906719931ad97ec839df8181df47ea780d96f6ea"
set "APK_SHA=774a5511f7034a4930e881114e202319cbdc34c5aaaa5c7c6b6d2902364e4c58"
"%ADB%" version
"%FASTBOOT%" --version
```

**使用 `.tar.gz` 候选包时**，用 `certutil` 计算归档和验证报告的 SHA-256，与 `SHA256SUMS.txt` 中对应文件名的哈希逐项比较。每个文件应在清单中出现一次，两项都相符才能解压。也可用仓库里的归档验证器复核发布包。 [归档验证说明](development.md) · [Microsoft CertUtil 说明](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/certutil#-hashfile)

```bat
type "%KIT%\SHA256SUMS.txt"
certutil -hashfile "%KIT%\pixel5-boot-bundle.tar.gz" SHA256
certutil -hashfile "%KIT%\release-verification.json" SHA256
```

使用新的 `candidate` 目录解压。如果同名目录已存在，先将它改名，再执行解压命令。

```bat
mkdir "%KIT%\candidate" && tar.exe -xzf "%KIT%\pixel5-boot-bundle.tar.gz" -C "%KIT%\candidate"
```

**核对两个镜像和 APK。** 以下命令适用于候选包和直接解压的打包 ZIP。三项应分别显示 `Patched boot SHA-256 OK`、`Stock boot SHA-256 OK` 和 `Manager APK SHA-256 OK`。如有文件缺失或哈希不匹配，先检查下载来源和配置，再进行手机操作。

```bat
certutil -hashfile "%PATCHED%" SHA256 | findstr /i /x /l /c:"%PATCHED_SHA%" && echo Patched boot SHA-256 OK || echo Patched boot SHA-256 FAILED
certutil -hashfile "%STOCK%" SHA256 | findstr /i /x /l /c:"%STOCK_SHA%" && echo Stock boot SHA-256 OK || echo Stock boot SHA-256 FAILED
certutil -hashfile "%APK%" SHA256 | findstr /i /x /l /c:"%APK_SHA%" && echo Manager APK SHA-256 OK || echo Manager APK SHA-256 FAILED
```

## 3. 用 ADB 核对手机和当前槽位

手机正常开机后，在 **设置 → 关于手机** 连点版本号开启开发者选项，再到 **设置 → 系统 → 开发者选项** 打开 USB 调试。连接电脑，解锁屏幕并确认 USB 调试授权。下方命令会提示你输入目标 Pixel 5 的 USB 序列号，复制 `adb devices -l` 那一行的第一列，设备状态应为 `device`。 [ADB 连接说明](https://developer.android.com/tools/adb)

```bat
"%ADB%" devices -l
set "SERIAL="
set /p "SERIAL=Pixel 5 USB serial? "
```

下面的命令会校验状态、机型、固件指纹和锁定状态，然后显示当前槽位。只有看到 `ANDROID_OK=1` 和有效的槽位后缀才继续。

```bat
set "ANDROID_OK="
set "ADB_STATE="
set "DEVICE="
set "FINGERPRINT="
set "FLASH_LOCKED="
set "ANDROID_SLOT="
if defined SERIAL (
  for /f "delims=" %A in ('""%ADB%" -s "%SERIAL%" get-state"') do @set "ADB_STATE=%A"
  for /f "delims=" %A in ('""%ADB%" -s "%SERIAL%" shell getprop ro.product.device"') do @set "DEVICE=%A"
  for /f "delims=" %A in ('""%ADB%" -s "%SERIAL%" shell getprop ro.build.fingerprint"') do @set "FINGERPRINT=%A"
  for /f "delims=" %A in ('""%ADB%" -s "%SERIAL%" shell getprop ro.boot.flash.locked"') do @set "FLASH_LOCKED=%A"
  for /f "delims=" %A in ('""%ADB%" -s "%SERIAL%" shell getprop ro.boot.slot_suffix"') do @set "ANDROID_SLOT=%A"
)
if "%ADB_STATE%"=="device" if "%DEVICE%"=="redfin" if "%FINGERPRINT%"=="google/redfin/redfin:14/UP1A.231105.001.B2/11260668:user/release-keys" if "%FLASH_LOCKED%"=="0" set "ANDROID_OK=1"
set ANDROID_OK
set ANDROID_SLOT
```

| 检查项 | 预期值 |
| --- | --- |
| ADB 状态 | `device` |
| 机型 | `redfin` |
| 固件指纹 | `google/redfin/redfin:14/UP1A.231105.001.B2/11260668:user/release-keys` |
| Bootloader 锁定状态 | `0`（已解锁） |
| 当前槽位后缀 | `_a` 或 `_b` |

输入上面槽位的字母。`_a` 输入 `a`，`_b` 输入 `b`。最后一条应显示相应的 `boot_a` 或 `boot_b`。

```bat
set "SLOT="
set "PARTITION="
set /p "SLOT=Current Android slot (a or b)? "
```

```bat
if defined ANDROID_OK if "%SLOT%"=="a" if "%ANDROID_SLOT%"=="_a" set "PARTITION=boot_a"
if defined ANDROID_OK if "%SLOT%"=="b" if "%ANDROID_SLOT%"=="_b" set "PARTITION=boot_b"
set PARTITION
```

## 4. 用 Fastboot 临时启动并验证 Manager

用 ADB 重启进入 Bootloader。等手机屏幕显示 Fastboot 界面，再执行第二组命令。

```bat
set "BOOTLOADER_OK="
if defined PARTITION "%ADB%" -s "%SERIAL%" reboot bootloader
```

```bat
"%FASTBOOT%" devices
set "BOOTLOADER_OK="
if defined SERIAL (
  ("%FASTBOOT%" -s "%SERIAL%" getvar is-userspace 2>&1 | findstr /x /r /c:" *is-userspace: *no *" /c:" *(bootloader) *is-userspace: *no *") && ("%FASTBOOT%" -s "%SERIAL%" getvar product 2>&1 | findstr /x /r /c:" *product: *redfin *" /c:" *(bootloader) *product: *redfin *") && ("%FASTBOOT%" -s "%SERIAL%" getvar unlocked 2>&1 | findstr /x /r /c:" *unlocked: *yes *" /c:" *(bootloader) *unlocked: *yes *") && set "BOOTLOADER_OK=1"
)
set BOOTLOADER_OK
"%FASTBOOT%" -s "%SERIAL%" getvar current-slot
```

序列号应和 ADB 中的一致。看到 `BOOTLOADER_OK=1` 表示模式、机型和解锁检查通过。活动槽位也应与第 3 节一致。都符合才执行临时启动。下面这条命令还会核对当前槽位和镜像 SHA-256。 [Android Fastboot 与 A/B 槽位说明](https://source.android.com/docs/core/ota/ab/ab_implement)

```bat
if defined SERIAL if defined BOOTLOADER_OK if defined PARTITION (
  ("%FASTBOOT%" -s "%SERIAL%" getvar current-slot 2>&1 | findstr /x /r /c:" *current-slot: *%SLOT% *" /c:" *(bootloader) *current-slot: *%SLOT% *") && (certutil -hashfile "%PATCHED%" SHA256 | findstr /i /x /l /c:"%PATCHED_SHA%") && "%FASTBOOT%" -s "%SERIAL%" boot "%PATCHED%"
)
```

等待 Android 完全开机并解锁屏幕，再做下列检查。`sys.boot_completed` 应返回 `1`，`getenforce` 应显示 `Enforcing`，内核配置应包含 `CONFIG_KSU=y` 和 `CONFIG_KSU_MANUAL_HOOK=y`。

```bat
"%ADB%" devices -l
"%ADB%" -s "%SERIAL%" shell getprop sys.boot_completed
"%ADB%" -s "%SERIAL%" shell getenforce
"%ADB%" -s "%SERIAL%" shell "zcat /proc/config.gz | grep -E '^CONFIG_KSU(=|_MANUAL_HOOK=)'"
```

上述结果都符合后，安装已校验的官方 APK。ADB 应显示 `Success`。

```bat
(certutil -hashfile "%APK%" SHA256 | findstr /i /x /l /c:"%APK_SHA%") && "%ADB%" -s "%SERIAL%" install -r "%APK%"
```

打开 Manager，首页应显示 **工作中（Working）**、内核 **`33314-5`**、管理器 **v3.4.2（`33355-5`）** 和 Hook **`Manual`**。若仍显示未安装或版本不符，先处理临时启动问题。若安装时出现签名冲突或版本降级提示，先核对手机已装 Manager 的来源、版本及需要保留的数据。 [Manager 兼容性记录](manager-33355.md)

如需验证 Root，在 Manager 超级用户页面找到 **Shell（`com.android.shell`）**，手动授权后执行下列命令，应看到 `uid=0(root)`。测试完可撤销授权，复跑时应无法取得 Root。

```bat
"%ADB%" -s "%SERIAL%" shell "su -c id"
```

只想临时试用的话，运行 `"%ADB%" -s "%SERIAL%" reboot` 即可回到原先槽位保存的 boot。想持续使用 33314 时，再进行下一节。

## 5. 正式刷入已验证的当前槽位

确认临时启动、Manager 状态和原厂镜像校验都通过。先用 ADB 进入 Bootloader，再重复第 4 节的 Fastboot 检查。若活动槽位和第 3 节不一致，暂缓刷入并核对固件。已存在 `flash-target.json` 时，确认它对应的手机状态，再将旧记录改名保存。

```bat
set "BOOTLOADER_OK="
if defined PARTITION "%ADB%" -s "%SERIAL%" reboot bootloader
```

确认设备和槽位后执行下面这一组。提示输入确认值时，输入第 3 节确定的 `boot_a` 或 `boot_b`。程序会再核对槽位与两个镜像的哈希，在写入前保存 `flash-target.json`。保留它，自动切槽后也能查到原来写入的分区。

```bat
set "CONFIRM="
set "FLASH_OK="
if defined BOOTLOADER_OK if defined PARTITION if not exist "%RECORD%" set /p "CONFIRM=Type %PARTITION% to flash the modified boot: "
```

```bat
set "FLASH_READY="
if defined SERIAL if defined BOOTLOADER_OK if defined PARTITION if "%CONFIRM%"=="%PARTITION%" if not exist "%RECORD%" set "FLASH_READY=1"
if defined FLASH_READY (
  ("%FASTBOOT%" -s "%SERIAL%" getvar current-slot 2>&1 | findstr /x /r /c:" *current-slot: *%SLOT% *" /c:" *(bootloader) *current-slot: *%SLOT% *") || set "FLASH_READY="
)
if defined FLASH_READY (
  (certutil -hashfile "%PATCHED%" SHA256 | findstr /i /x /l /c:"%PATCHED_SHA%") || set "FLASH_READY="
)
if defined FLASH_READY (
  (certutil -hashfile "%STOCK%" SHA256 | findstr /i /x /l /c:"%STOCK_SHA%") || set "FLASH_READY="
)
if defined FLASH_READY (
  (> "%RECORD%" echo {"serial":"%SERIAL%","firmware":"UP1A.231105.001.B2","partition":"%PARTITION%","stock_sha256":"%STOCK_SHA%"}) && "%FASTBOOT%" -s "%SERIAL%" flash "%PARTITION%" "%PATCHED%" && set "FLASH_OK=1"
)
if not defined FLASH_OK echo Flash did not complete. Check slot, checksums, confirmation and Fastboot output.
```

等 Fastboot 显示 `Writing 'boot_a' … OKAY` 或 `Writing 'boot_b' … OKAY`，再执行重启。如果报错，保留刷入记录并按第 6 节排查。手机正在写入时请保持 USB 连接。

```bat
if defined FLASH_OK "%FASTBOOT%" -s "%SERIAL%" reboot
```

手机完全开机后，检查开机状态、槽位和 SELinux。Manager 应仍显示 **工作中**。这些结果与临时启动一致时，可以再正常重启一次。

```bat
"%ADB%" -s "%SERIAL%" shell getprop sys.boot_completed
"%ADB%" -s "%SERIAL%" shell getprop ro.boot.slot_suffix
"%ADB%" -s "%SERIAL%" shell getenforce
```

## 6. 刷回原厂 boot

需要退出 Root 或正式刷入后无法开机时，恢复第 5 节**实际写入的分区**。如果关闭过 CMD，先重做第 2 节开头的路径设置，再查看刷入记录。旧版教程生成的 `flash-target.json` 也可用同一条命令查看。

```bat
type "%RECORD%"
```

确认记录中的 `firmware` 是 `UP1A.231105.001.B2`，`stock_sha256` 与第 2 节的 `STOCK_SHA` 一致。按记录输入 `serial` 和 `partition`。即使手机后来自动切槽，恢复目标也按记录填写。

```bat
set "SERIAL="
set "BOOTLOADER_OK="
set "RESTORE_PARTITION="
set "RESTORE_SLOT="
set /p "SERIAL=USB serial from flash-target.json? "
```

```bat
set /p "RESTORE_PARTITION=Partition from flash-target.json (boot_a or boot_b)? "
```

```bat
if "%RESTORE_PARTITION%"=="boot_a" set "RESTORE_SLOT=a"
if "%RESTORE_PARTITION%"=="boot_b" set "RESTORE_SLOT=b"
set RESTORE_SLOT
```

系统能开机时，运行 `"%ADB%" -s "%SERIAL%" reboot bootloader`。若系统无法开机，先关机，按住**音量减**，再按住**电源键**，直到出现 Fastboot 界面。重复第 4 节的 Fastboot 检查，确认设备序列号、`redfin`、已解锁和 Bootloader 模式。记下当前活动槽位，用于决定恢复后怎样重启。 [Google 的 Pixel 5 Fastboot 按键说明](https://source.android.com/docs/setup/reference/fastboot-keys)

输入记录里的分区名进行确认。命令会再次检查原厂镜像的 SHA-256，然后刷入记录中的分区。

```bat
set "CONFIRM="
set "RESTORE_OK="
if defined BOOTLOADER_OK if defined RESTORE_SLOT set /p "CONFIRM=Type %RESTORE_PARTITION% to restore stock boot: "
```

```bat
if defined SERIAL if defined BOOTLOADER_OK if defined RESTORE_SLOT if "%CONFIRM%"=="%RESTORE_PARTITION%" (
  (certutil -hashfile "%STOCK%" SHA256 | findstr /i /x /l /c:"%STOCK_SHA%") && "%FASTBOOT%" -s "%SERIAL%" flash "%RESTORE_PARTITION%" "%STOCK%" && set "RESTORE_OK=1"
)
if not defined RESTORE_OK echo Restore did not complete. Check device, partition, stock checksum and Fastboot output.
```

刷回显示 `OKAY` 后，如果当前活动槽就是刚恢复的槽，执行 `if defined RESTORE_OK "%FASTBOOT%" -s "%SERIAL%" reboot`。如果手机已自动切槽，只有在确认记录中的原槽仍是本教程的原厂固件，并且需要验证刚恢复的槽时，才将已恢复槽设为活动槽再重启。 [Android A/B 槽管理说明](https://source.android.com/docs/core/ota/ab/ab_implement)

```bat
if defined RESTORE_OK (
  "%FASTBOOT%" -s "%SERIAL%" set_active "%RESTORE_SLOT%" && "%FASTBOOT%" -s "%SERIAL%" reboot
)
```

进入系统后，确认开机完成、槽位符合预期，再打开 Manager。若手机只安装过本教程的 KernelSU，恢复原厂 boot 后 Manager 应显示未安装，`su -c id` 应无法返回 UID 0。Manager APK 可以在系统设置中另行卸载。

```bat
"%ADB%" -s "%SERIAL%" shell getprop sys.boot_completed
"%ADB%" -s "%SERIAL%" shell getprop ro.boot.slot_suffix
"%ADB%" -s "%SERIAL%" shell "su -c id"
```

原厂镜像丢失时，从 Google 工厂镜像页面获取 **Pixel 5 / `redfin` / `UP1A.231105.001.B2`** 工厂包。可在仓库根目录用下面的 CMD 命令提取并验证原厂 boot，再保存到本教程的 `candidate` 目录。启动故障优先恢复已记录的单个 boot 分区。 [Google Pixel 工厂镜像](https://developers.google.com/android/images)

```bat
python tools\factory.py --archive "C:\path\to\redfin-up1a.231105.001.b2-factory-4e5a2679.zip" --output-dir verified-stock
```

如果刷入记录丢失，先从刷入时的终端日志找回实际写入的 `boot_a` 或 `boot_b`。只有确认分区、设备序列号和原槽固件后才继续恢复。

## 常见问题

| 现象 | 检查办法 |
| --- | --- |
| ADB 显示 `unauthorized` | 解锁屏幕，确认此电脑的 USB 调试授权，再运行 `"%ADB%" devices -l`。 |
| Android 能识别，Fastboot 列表为空 | 打开 Windows 设备管理器检查 Google USB 驱动，或换一根数据线与电脑直连 USB 口。 |
| 显示 `fastbootd` 或 `is-userspace: yes` | 用 `"%FASTBOOT%" -s "%SERIAL%" reboot bootloader` 进入 Bootloader Fastboot 后重查。 |
| 临时启动时出现 `boot.img missing cmdline or OS version` | 项目真机记录中出现过这条提示。检查 Fastboot 是否报告 `OKAY`，以及 Android 是否实际开机、Manager 是否识别 `33314-5`。 |
| 正式刷入后卡开机或回到 Fastboot | 按第 6 节恢复记录中的槽位。若临时启动阶段就异常，先回到原系统排查。 |
| `uname -r` 与原厂相同 | 项目保留原厂内核 release 字符串以兼容 vendor 模块。请用 Manager 显示的 `33314-5` 与运行中的 KSU 配置确认。 |
