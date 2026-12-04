# Pixel 5 KernelSU Next Builder

[简体中文](README.zh-CN.md) · [正體中文](README.zh-TW.md)

[Pixel 5 flashing and stock boot recovery guide (Chinese)](docs/flashing.zh-CN.md)

Build a KernelSU Next kernel for Pixel 5 using GitHub Actions.

## Supported configuration

| Item | Supported configuration |
| --- | --- |
| Device | Google Pixel 5 (`redfin`) |
| OS | Google stock Android 14 |
| Firmware | `UP1A.231105.001.B2` |
| Kernel | `4.19.278-g7b0944645172-ab10812814` |
| KernelSU Next | `v3.4.0-legacy-pixel5` · 33314 · UAPI 5 |
| Manager | UAPI 5 · [official release catalog](sources/manager.lock.json) |
| Integration | Built-in, manual hooks; stock CFI/LTO/MODVERSIONS retained |
| Optional SUSFS | v1.5.5 NON-GKI / kernel-4.19; experimental profile ([33306 device record](docs/susfs-validation.md)) |
| Bootloader | Unlocked |
| Validation | 33314 standard passed boot, Shell root, module and Wi‑Fi checks on one Pixel 5. See the [device record](docs/validation.md). |

The Manager catalog selects the default release and the explicitly supported alternatives. CI checks every listed APK and the ARM64 source ABI. The build validates the selection offline and boot packing verifies the selected APK. The [Manager compatibility record](docs/manager-33355.md) describes the device validation.

Only the device and stock firmware listed above are supported. Exact source versions are recorded in the [kernel profile](profiles/redfin-up1a-231105-001-b2.json) and [Manager lock](sources/manager.lock.json).

## GitHub Actions

1. Fork this repository and enable **Actions** in your fork.
2. Open **Actions → Pixel 5 KernelSU Next → Run workflow**.
3. Choose `build-and-pack` for a boot image or `build` for the kernel alone. Select `redfin-up1a-231105-001-b2` for the standard kernel or `redfin-up1a-231105-001-b2-susfs` for the experimental SUSFS kernel.
4. Wait for the build and ABI checks to succeed.
5. Open the successful run and download `pixel5-<profile>-<run_number>` from **Artifacts**, matching the selected profile.

The artifact contains `Image.lz4`, ABI reports, build metadata and logs. Failed builds can upload logs and reports named `pixel5-diagnostics-…`.

Leave `baseline_run_id` empty for a fresh stock baseline. A successful earlier standard-profile run in your fork can supply the stock baseline across KernelSU Next upgrades after source, checksum and stock-config validation. Each build still compares every stock export CRC.

The SUSFS artifact also includes `ksu_susfs_arm64`, its source lock, and `pixel5-susfs-module-v1.5.5.zip`. Install this mountless module only after booting the matching SUSFS kernel. SUS_SU and automatic overlayfs spoofing are disabled. SUSFS does not guarantee that every app will accept a rooted or unlocked device.

`build-and-pack` verifies, compiles, packages and uploads the boot image in one job on one runner. Choose `pack` with the same profile and `run_id` to reuse a verified kernel artifact, including when a combined run uploaded its kernel before packing failed. Before upload, the job checks the factory images, 218 stock modules, AVB footer, official Manager APK and ARM64 UAPI.

The boot artifact includes a verification report with the official APK download URL and checksum. Set `manager_version` to pair the boot artifact with another listed Manager. To run the same signature and Manifest checks locally, install Android SDK Build Tools 35.0.0 and run:

```bash
python3 tools/verify_manager.py --download --all-versions \
  --build-tools "$ANDROID_HOME/build-tools/35.0.0"
```

In the same workflow, choose `compare` for two independent builds, `release` to prepare a candidate on `main`, `check` for tooling, or `verify-manager` for the official APK and UAPI checks. Stable publication requires a successful comparison and physical validation for the exact boot and Manager 33355 APK. [Operations and inputs](README.zh-CN.md#github-actions-使用方式) · [Physical validation](docs/validation.md#33314-device-acceptance)
