# Pixel 5 正式刷入（Windows CMD）

适用于 **Pixel 5（`redfin`）、原厂 Android 14 `UP1A.231105.001.B2`、已解锁 Bootloader**。镜像为标准版 KernelSU Next **33314**。

## 1. 准备镜像

把刷机包里的 `boot-redfin-up1a-231105-001-b2-ksun.img` 放进含有 `adb.exe` 和 `fastboot.exe` 的 `platform-tools` 文件夹。在该文件夹的资源管理器地址栏输入 `cmd` 并回车。 [标准版刷机包](https://github.com/GUSHU101/pixel5-kernelsu-next/actions/runs/47356551364/artifacts/15856876647) · [Windows Platform-Tools](https://developer.android.com/tools/releases/platform-tools)

## 2. 进入 Fastboot

手机打开 USB 调试，只连接这台 Pixel 5。确认 `adb devices` 只列出一台 `device`，机型和固件分别返回 `redfin`、`UP1A.231105.001.B2`。

```bat
adb devices
adb shell getprop ro.product.device
adb shell getprop ro.build.id
```

```bat
adb reboot bootloader
```

等手机显示 Fastboot 界面，确认序列号一致，再查当前槽位。

```bat
fastboot devices
fastboot getvar current-slot
```

## 3. 写入当前槽位

**只执行对应的一条，记下写入的分区。**

**`current-slot: a`**

```bat
fastboot flash boot_a boot-redfin-up1a-231105-001-b2-ksun.img
```

**`current-slot: b`**

```bat
fastboot flash boot_b boot-redfin-up1a-231105-001-b2-ksun.img
```

看到对应分区的 `Writing … OKAY` 后重启。

```bat
fastboot reboot
```
