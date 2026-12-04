# Pixel 5 刷入 KernelSU Next 33314 教程

本教程适用于 **Pixel 5（`redfin`）、Google 原厂 Android 14 `UP1A.231105.001.B2`、已解锁 Bootloader**。使用标准版 KernelSU Next `33314`（上游 `465490a`）和官方 Manager `33355`（v3.4.2）。这个标准版候选镜像已在一台 Pixel 5 上验证临时启动、三次正常开机和原厂 boot 恢复。 [真机验证记录](validation.md)

下面的命令面向 Windows PowerShell。请按小节逐步执行，使用同一个窗口保留变量。先备份照片、文件和应用数据，使用可靠的数据线直连电脑。刷入只涉及当前槽位的 `boot`，请保留候选包中的原厂镜像用于恢复。修改后的镜像使用 AVB 测试签名，使用期间应保持 Bootloader 解锁。 [Android 启动验证与设备状态](https://source.android.com/docs/security/features/verifiedboot/device-state)

如果 Bootloader 仍锁定，请先备份并按 Google 官方流程解锁。**确认解锁会清空手机数据**。解锁完成后重新进入系统，设置 USB 调试，再核对本教程要求的固件版本。若设备的 OEM 解锁选项不可用，请先确认该手机能否按官方流程解锁。 [Google 的 Bootloader 解锁说明](https://source.android.com/docs/core/architecture/bootloader/locking_unlocking)

## 1. 下载工具和文件

在下载目录新建 `Pixel5-33314` 文件夹。将 Google Windows Platform-Tools 解压到其中的 `platform-tools` 子目录，确认里面有 `adb.exe` 和 `fastboot.exe`。Windows 识别不到 USB 接口时可安装 Google USB 驱动。 [Platform-Tools](https://developer.android.com/tools/releases/platform-tools) · [Google USB 驱动](https://developer.android.com/studio/run/win-usb)

在下方 Actions 运行页面登录 GitHub，下载 **`release-candidate-attempt-2`**。将下载的外层 ZIP 解压，把里面这三个文件放进 `Pixel5-33314`。再把官方 Manager APK 下载到同一目录。 [已验证的标准版候选包](https://github.com/GUSHU101/pixel5-kernelsu-next/actions/runs/47217035531/artifacts/15777828757) · [Manager 33355 APK](https://github.com/KernelSU-Next/KernelSU-Next/releases/download/v3.4.2/KernelSU_Next_v3.4.2_33355-release.apk)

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

如果原候选包已过期，打开 **Pixel 5 KernelSU Next → Run workflow**，选择 `main`、`operation=build-and-pack` 和标准 profile `redfin-up1a-231105-001-b2`。Manager 留空使用默认的 `33355`。同一个任务成功后，从 **Artifacts** 下载 `pixel5-packed-…`，直接解压到 `Pixel5-33314\candidate`，确保两个 `.img` 文件就在 `candidate` 内。执行第 2 节的路径与校验函数设置，然后从「分别核对修改版 boot、原厂 boot 和 Manager APK」开始。 [统一工作流](https://github.com/GUSHU101/pixel5-kernelsu-next/actions/workflows/pixel5.yml)

## 2. 校验候选包和恢复文件

打开 PowerShell。若文件放在其他位置，将第一行的路径改为实际目录。

```powershell
$kit = Join-Path $env:USERPROFILE 'Downloads\Pixel5-33314'
Set-Location -LiteralPath $kit -ErrorAction Stop
$adb = Join-Path $kit 'platform-tools\adb.exe'
$fastboot = Join-Path $kit 'platform-tools\fastboot.exe'
& $adb version
& $fastboot --version

function Assert-Sha256 {
    param([string]$Path, [string]$Expected)
    $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($actual -ne $Expected) {
        throw "SHA-256 mismatch: $Path"
    }
    Write-Host "SHA-256 OK: $Path"
}
```

核对候选包外层清单后，将归档解压到一个新目录。若 `candidate` 已存在，请将它移出工作目录或改名后重试。熟悉 Python 和 OpenSSL 的用户也可把三个归档文件单独放到一个目录，用仓库里的 `verify_release_archive.py` 复核整个发布包。 [归档验证说明](development.md)

```powershell
$manifest = Get-Content -LiteralPath '.\SHA256SUMS.txt' -ErrorAction Stop
foreach ($name in @('pixel5-boot-bundle.tar.gz', 'release-verification.json')) {
    $pattern = '^([0-9a-f]{64})  ' + [regex]::Escape($name) + '$'
    $entry = @($manifest | Where-Object { $_ -cmatch $pattern })
    if ($entry.Count -ne 1) { throw "Missing or duplicate checksum for $name" }
    Assert-Sha256 -Path $name -Expected (($entry[0] -split '  ', 2)[0])
}

$images = Join-Path $kit 'candidate'
New-Item -ItemType Directory -Path $images -ErrorAction Stop | Out-Null
tar.exe -xzf '.\pixel5-boot-bundle.tar.gz' -C $images
if ($LASTEXITCODE -ne 0) { throw 'Could not extract the candidate archive' }
```

分别核对修改版 boot、原厂 boot 和 Manager APK。这里固定的是项目真机记录所对应的标准版镜像 SHA-256。三项都应显示 `SHA-256 OK`。如有任何一项不匹配，结束本次操作并检查下载来源与选择的 profile。

```powershell
$images = Join-Path $kit 'candidate'
$patched = Join-Path $images 'boot-redfin-up1a-231105-001-b2-ksun.img'
$stock = Join-Path $images 'stock-boot.img'
$apk = Join-Path $kit 'KernelSU_Next_v3.4.2_33355-release.apk'
$patchedSha = '271edc58a60b4ed568ec091e6671c9f9e4888b5833a7465b79e940afd1b74517'
$stockSha = 'e2ce2f175d3443218c2d2a01906719931ad97ec839df8181df47ea780d96f6ea'
$apkSha = '774a5511f7034a4930e881114e202319cbdc34c5aaaa5c7c6b6d2902364e4c58'

Assert-Sha256 -Path $patched -Expected $patchedSha
Assert-Sha256 -Path $stock -Expected $stockSha
Assert-Sha256 -Path $apk -Expected $apkSha
```

## 3. 核对手机和当前槽位

手机正常开机后，在 **设置 → 关于手机** 连点版本号开启开发者选项，再在 **设置 → 系统 → 开发者选项** 打开 USB 调试。连接电脑，解锁屏幕并确认 USB 调试授权。下面提示输入的序列号是 `adb devices -l` 中目标手机所在行的第一列，状态应为 `device`。 [ADB 连接说明](https://developer.android.com/tools/adb)

```powershell
& $adb devices -l
$serial = (Read-Host 'Enter the Pixel 5 serial shown above').Trim()
if ($serial -cnotmatch '^[A-Za-z0-9]+$') { throw 'Enter the USB serial of the target Pixel 5' }
if ((& $adb -s $serial get-state) -ne 'device') {
    throw 'ADB is not authorized or the target is unavailable'
}

$device = & $adb -s $serial shell getprop ro.product.device
$fingerprint = & $adb -s $serial shell getprop ro.build.fingerprint
$unlocked = & $adb -s $serial shell getprop ro.boot.flash.locked
$slotSuffix = & $adb -s $serial shell getprop ro.boot.slot_suffix

if ($device -ne 'redfin' -or
    $fingerprint -cne 'google/redfin/redfin:14/UP1A.231105.001.B2/11260668:user/release-keys' -or
    $unlocked -ne '0' -or $slotSuffix -notmatch '^_[ab]$') {
    throw 'Expected an unlocked Pixel 5 on the exact stock Android 14 B2 firmware'
}
$plannedSlot = $slotSuffix.Substring(1)
Write-Host "Verified firmware and boot slot: $plannedSlot"
```

进入 Bootloader 前，先定义下列核对函数。它从指定手机读取 Fastboot 状态，只接受解锁的 `redfin`、Bootloader 模式和有效槽位。

```powershell
function Read-FastbootValue {
    param([string]$Name)
    $lines = & $fastboot -s $serial getvar $Name 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { throw "Fastboot getvar failed: $Name" }
    $pattern = '^(?:\(bootloader\)\s*)?' + [regex]::Escape($Name) + ':\s*(\S+)\s*$'
    $values = @(foreach ($line in $lines) {
        if ($line -match $pattern) { $Matches[1] }
    })
    if ($values.Count -ne 1) { throw "Cannot determine Fastboot value: $Name" }
    return $values[0]
}

function Get-PixelBootSlot {
    if ((Read-FastbootValue 'is-userspace') -ne 'no' -or
        (Read-FastbootValue 'product') -ne 'redfin' -or
        (Read-FastbootValue 'unlocked') -ne 'yes') {
        throw 'Expected an unlocked redfin in bootloader Fastboot'
    }
    $current = Read-FastbootValue 'current-slot'
    if ($current -cnotmatch '^[ab]$') { throw 'Unknown boot slot' }
    return $current
}
```

## 4. 临时启动并验证 Manager

先临时启动镜像。这一步把镜像传给 Bootloader 启动，正式刷入放在下一节。手机进入 Fastboot 界面后，`fastboot devices` 应显示同一台设备的序列号。 [Android Fastboot 与 A/B 槽位说明](https://source.android.com/docs/core/ota/ab/ab_implement)

```powershell
& $adb -s $serial reboot bootloader
if ($LASTEXITCODE -ne 0) { throw 'Could not enter bootloader' }
```

```powershell
& $fastboot devices
& {
    $fastbootSlot = Get-PixelBootSlot
    if ($fastbootSlot -ne $plannedSlot) { throw 'The boot slot changed. Recheck the firmware and slot.' }
    Assert-Sha256 -Path $patched -Expected $patchedSha
    & $fastboot -s $serial boot $patched
    if ($LASTEXITCODE -ne 0) { throw 'Temporary boot failed. Stop here and diagnose the error.' }
}
```

等待 Android 完全开机，解锁屏幕后执行下列命令。`sys.boot_completed` 应返回 `1`，`getenforce` 应显示 `Enforcing`，内核配置应包含 `CONFIG_KSU=y` 和 `CONFIG_KSU_MANUAL_HOOK=y`。

```powershell
& $adb devices -l
& $adb -s $serial shell getprop sys.boot_completed
& $adb -s $serial shell getenforce
& $adb -s $serial shell 'zcat /proc/config.gz | grep -E "^CONFIG_KSU(=|_MANUAL_HOOK=)"'
```

确认上述结果后，安装下载并校验过的官方 APK。

```powershell
Assert-Sha256 -Path $apk -Expected $apkSha
& $adb -s $serial install -r $apk
if ($LASTEXITCODE -ne 0) { throw 'Manager installation failed' }
```

打开 Manager，首页应显示 **工作中（Working）**、内核 **`33314-5`**、管理器 **v3.4.2（`33355-5`）** 和 Hook **`Manual`**。若仍显示未安装或版本不符，先处理临时启动问题。若安装时出现签名冲突或版本降级提示，先核对手机已装 Manager 的版本、来源及需要保留的数据。 [Manager 兼容性记录](manager-33355.md)

可选的 Root 验证是在 Manager 的超级用户页面找到 **Shell（`com.android.shell`）**，手动授权后执行下列命令。应看到 `uid=0(root)`。测试完可在同一页面撤销授权，复跑时 Shell 应无法取得 Root。

```powershell
& $adb -s $serial shell 'su -c id'
```

如果只想临时试用，现在正常重启即可启动原先槽位里保存的 boot。想持续使用 33314 时，再进行正式刷入。

## 5. 正式刷入已验证的当前槽位

确认临时启动、Manager 状态和原厂镜像校验都通过。执行第一段进入 Bootloader，看到 Fastboot 界面后再执行第二段。命令将槽位写入本地 `flash-target.json`，即使后续启动失败或自动切槽，也能查到实际改动的分区。手机显示正在写入时应保持 USB 连接。

```powershell
& $adb -s $serial reboot bootloader
if ($LASTEXITCODE -ne 0) { throw 'Could not enter bootloader' }
```

```powershell
& {
    $actualSlot = Get-PixelBootSlot
    if ($actualSlot -ne $plannedSlot) { throw 'The boot slot changed. Stop and recheck.' }
    Assert-Sha256 -Path $patched -Expected $patchedSha
    Assert-Sha256 -Path $stock -Expected $stockSha

    $partition = "boot_$actualSlot"
    $recordPath = Join-Path $kit 'flash-target.json'
    if (Test-Path -LiteralPath $recordPath) { throw 'Keep the existing recovery record in a separate folder first' }
    if ((Read-Host "Type $partition to confirm flashing the modified boot") -cne $partition) {
        throw 'Flash cancelled'
    }
    [pscustomobject]@{
        serial = $serial
        firmware = 'UP1A.231105.001.B2'
        partition = $partition
        stock_sha256 = $stockSha
    } | ConvertTo-Json | Set-Content -LiteralPath $recordPath -Encoding UTF8 -ErrorAction Stop

    & $fastboot -s $serial flash $partition $patched
    if ($LASTEXITCODE -ne 0) { throw 'Flash failed. Keep the recorded slot and follow recovery if needed.' }
    & $fastboot -s $serial reboot
}
```

刷入应显示 `Writing 'boot_a' … OKAY` 或 `Writing 'boot_b' … OKAY`，与记录的分区一致。正常开机后检查槽位后缀、SELinux 和 Manager 状态，与临时启动结果一致时，再尝试一次正常重启。

```powershell
& $adb -s $serial shell getprop sys.boot_completed
& $adb -s $serial shell getprop ro.boot.slot_suffix
& $adb -s $serial shell getenforce
```

## 6. 刷回原厂 boot

需要退出 Root 或正式刷入后无法开机时，恢复第 5 节实际写入的那个 `boot_a` 或 `boot_b`。若重新打开了 PowerShell，先执行第 2 节的路径和校验函数设置，以及第 3 节的两个 Fastboot 函数定义，然后读取原刷入记录。

```powershell
. {
    $images = Join-Path $kit 'candidate'
    $stock = Join-Path $images 'stock-boot.img'
    $stockSha = 'e2ce2f175d3443218c2d2a01906719931ad97ec839df8181df47ea780d96f6ea'
    $saved = Get-Content -LiteralPath (Join-Path $kit 'flash-target.json') -Raw -ErrorAction Stop | ConvertFrom-Json
    if ($saved.serial -cnotmatch '^[A-Za-z0-9]+$' -or $saved.firmware -ne 'UP1A.231105.001.B2' -or
        $saved.partition -cnotmatch '^boot_[ab]$' -or $saved.stock_sha256 -ne $stockSha) {
        throw 'The recovery record does not match this Pixel 5 image'
    }
    $serial = $saved.serial
    $restorePartition = $saved.partition
}
```

系统能开机时，执行 `& $adb -s $serial reboot bootloader`。若系统无法开机，让 Pixel 5 关机，按住**音量减**，再按住**电源键**，直到出现 Fastboot 界面。确认进入 Bootloader 后，再恢复原厂 boot。 [Google 的 Pixel 5 Fastboot 按键说明](https://source.android.com/docs/setup/reference/fastboot-keys)

```powershell
. {
    $current = Get-PixelBootSlot
    Assert-Sha256 -Path $stock -Expected $stockSha
    if ((Read-Host "Type $restorePartition to restore the stock boot image") -cne $restorePartition) {
        throw 'Recovery cancelled'
    }
    & $fastboot -s $serial flash $restorePartition $stock
    if ($LASTEXITCODE -ne 0) { throw 'Stock boot restore failed. Keep the phone in Fastboot.' }
    Write-Host "Restored $restorePartition. Current active slot: $current"
}
```

若当前活动槽就是恢复的槽位，执行 `& $fastboot -s $serial reboot`。如果 Bootloader 已自动切槽，且你确认记录中的原槽仍对应相同原厂固件，要验证刚恢复的分区时，先将已恢复槽设为活动槽，再重启。 [Android A/B 槽管理说明](https://source.android.com/docs/core/ota/ab/ab_implement)

```powershell
$restoredSlot = $restorePartition.Substring(5)
& $fastboot -s $serial set_active $restoredSlot
if ($LASTEXITCODE -ne 0) { throw 'Could not select the restored slot' }
& $fastboot -s $serial reboot
```

进入系统后，确认开机完成、槽位与预期一致，并查看 Manager。若手机只安装过本教程的 KernelSU，恢复原厂 boot 后 Manager 应显示未安装，`su -c id` 也应无法返回 UID 0。恢复 boot 和卸载 Manager APK 是两个独立操作。

原厂镜像丢失时，从 Google 工厂镜像页面获取 **Pixel 5 / `redfin` / `UP1A.231105.001.B2`** 工厂包。可在仓库根目录用下面的命令提取并验证原厂 boot，再保存到本教程的候选目录。启动故障优先恢复已记录的单个 boot 分区。 [Google Pixel 工厂镜像](https://developers.google.com/android/images)

```powershell
python tools/factory.py --archive 'C:\path\to\redfin-up1a.231105.001.b2-factory-4e5a2679.zip' --output-dir verified-stock
```

如果刷入记录丢失，先从刷入时的终端日志找回实际写入的 `boot_a` 或 `boot_b`。只有确认分区、设备序列号和原槽固件后才继续恢复。

## 常见问题

| 现象 | 检查办法 |
| --- | --- |
| ADB 显示 `unauthorized` | 解锁屏幕，确认此电脑的 USB 调试授权，再运行 `& $adb devices -l`。 |
| Android 能识别，Fastboot 列表为空 | 打开 Windows 设备管理器检查 Google USB 驱动，或换一根数据线与电脑直连 USB 口。 |
| 显示 `fastbootd` 或 `is-userspace: yes` | 用 `& $fastboot -s $serial reboot bootloader` 进入 Bootloader Fastboot 后重查。 |
| 临时启动时出现 `boot.img missing cmdline or OS version` | 项目真机记录中出现过这条提示。检查 Fastboot 是否报告 `OKAY`，以及 Android 是否实际开机、Manager 是否识别 `33314-5`。 |
| 正式刷入后卡开机或回到 Fastboot | 按第 6 节恢复记录中的槽位。若临时启动阶段就异常，先回到原系统排查。 |
| `uname -r` 与原厂相同 | 项目保留原厂内核 release 字符串以兼容 vendor 模块。请用 Manager 显示的 `33314-5` 与运行中的 KSU 配置确认。 |
