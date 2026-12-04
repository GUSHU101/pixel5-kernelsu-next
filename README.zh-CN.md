# Pixel 5 KernelSU Next 构建器

[English](README.md) · [正體中文](README.zh-TW.md)

**[Pixel 5 刷入教程（Windows PowerShell）](docs/flashing.zh-CN.md)** · 包括核对固件、临时启动、正式刷入、Manager 验证和原厂 boot 恢复。

通过 GitHub Actions 为 Pixel 5 构建、校验并打包 KernelSU Next 内核。

## 已锁定的配置

| 项目 | 配置 |
| --- | --- |
| 设备 | Google Pixel 5（`redfin`） |
| 系统 | Google 原厂 Android 14 |
| 固件 | `UP1A.231105.001.B2` |
| 内核 | `4.19.278-g7b0944645172-ab10812814` |
| KernelSU Next | `v3.4.0-legacy-pixel5` · 33314 · UAPI 5 |
| Manager | [兼容版本目录](sources/manager.lock.json) · UAPI 5 |
| 集成方式 | 内置、manual hooks；保留原厂 CFI/LTO/MODVERSIONS |
| 可选 SUSFS | v1.5.5 NON-GKI / kernel-4.19 实验 profile |
| Bootloader | 必须已解锁 |

本项目采用 KernelSU Next 上游 `465490a`，版本为 `33314`，包含旧版内核 SELinux 写锁修复。Manager 33355 的最低内核版本是 `33188`，双方 UAPI 都是 `5`。标准版已在一台 Pixel 5 完成开机、Shell Root 授权与撤销、模块脚本和 Wi‑Fi 验证。完整硬件验收仍在进行。见 [真机验证记录](docs/validation.md)。

仅支持表中的设备和原厂固件。不要把产物用于其他机型、其他固件或锁定的 bootloader。

## GitHub Actions 使用方式

打开 **Actions → Pixel 5 KernelSU Next → Run workflow**，选 `main`、`operation` 和 `profile`。标准版 profile 是 `redfin-up1a-231105-001-b2`，SUSFS 实验版加 `-susfs`。使用 Fork 构建时，先为该 Fork 启用 Actions。 [统一工作流](https://github.com/GUSHU101/pixel5-kernelsu-next/actions/workflows/pixel5.yml)

| `operation` | 用途 | 需要填写 |
| --- | --- | --- |
| `build-and-pack`（默认） | 编译并打包可刷入的 boot | 选 profile，其余可留空 |
| `build` | 仅编译内核并校验 ABI | 选 profile |
| `pack` | 用已有内核重新打包 | `run_id` 填构建运行 ID |
| `compare` | 比对同一提交和配置的两次独立构建 | `run_id` 和 `comparison_run_id` 填两个构建运行 ID |
| `release` | 生成发布候选包 | `run_id` 填 `main` 的打包运行 ID，`publication` 默认只生成产物 |
| `check` | 运行工具、工作流和管理器检查 | 使用默认值 |
| `verify-manager` | 验证官方 Manager APK 签名、清单和 ARM64 UAPI | 使用默认值 |

推送和 PR 会自动执行工具和 Manager 检查。成功构建产物名为 `pixel5-<profile>-<run_number>`，打包产物名为 `pixel5-packed-<profile>-<run_number>`。表里的运行 ID 使用运行页面地址中 `/runs/` 后面的数字。

失败的构建会将已有的日志和报告另存为 `pixel5-diagnostics-…`。下载构建产物后，可运行 `python tools/artifact.py --artifact-dir <目录> --profile <配置名>` 检查完整性。

`baseline_run_id` 留空时会重新构建原厂基准。升级 KernelSU Next 时也可以使用本 Fork 中较早且成功的标准 profile run 提供原厂基准。工作流会核验 run 类型、源码锁、校验和和原厂配置，再逐项比对新内核的原厂导出符号 CRC。

## 自动打包 boot

`build-and-pack` 在同一个 GitHub Job 和 Ubuntu runner 上完成 Manager 校验、编译、ABI 校验、boot 打包和上传。运行结束后，在 **Artifacts** 下载 `pixel5-packed-…`，解压即可按刷入教程使用。如果日志显示内核产物已上传，之后的打包步骤失败，可用这次的运行 ID 选 `pack`，复用已校验的内核。

如果已经有成功的构建，选 `pack`，在 `run_id` 填构建运行 ID，并使用同一个 profile。两种方式都使用 GitHub 的 Ubuntu runner，可以从 Windows 浏览器操作。打包会完成以下校验和准备工作。

- 验证 build run 身份和产物清单；
- 下载并校验固定 SHA-256 的官方 factory image；
- 检查原厂 `vendor_boot` 中所有模块的 vermagic 和导入 CRC；
- 保留原厂 ramdisk，替换内核；
- 重新生成并验证 AVB footer；
- 同时提供原厂 boot 备份、打包报告、官方 Manager 下载链接和完整校验和。

SUSFS profile 的打包产物还会包含匹配的 `pixel5-susfs-module-v1.5.5.zip`。SUS_SU 和自动 overlayfs 伪装保持关闭；SUSFS 不能保证第三方应用接受 root 或已解锁设备。

## 本地打包

使用 Python 3.11+，并确保 `lz4` 与 `openssl` 在 PATH 中。下载匹配的构建产物后，用下面的命令核验并打包标准版。SUSFS 版在三条命令中都使用 `--profile redfin-up1a-231105-001-b2-susfs`。

```bash
python tools/artifact.py --artifact-dir artifacts
python tools/factory.py --archive factory.zip --output-dir stock
python tools/pack_boot.py --stock-dir stock --artifact-dir artifacts --output-dir packed
```

`python tools/factory.py --url` 会显示锁定的 Google 工厂包下载地址。提取器直接读取内层 ZIP，并在两个镜像的 SHA-256 均匹配后生成 `stock` 目录。

## Manager 验证和版本选择

打包时可填 `manager_version` 选择兼容目录中的版本，留空使用默认版本。运行会将实际 APK 的验证结果和官方下载地址写入 `manager-verification.json`。本地安装 Android SDK Build Tools 35.0.0 后，也可自行验证已下载的 APK：

```bash
python3 tools/verify_manager.py \
  --apk KernelSU_Next_v3.4.2_33355-release.apk \
  --build-tools <SDK目录>/build-tools/35.0.0
```

带 `--build-tools` 时会用 Google 的 `apksigner` 和 `aapt2` 验证数字签名、包名及实际版本。报告中的 `runtime_compatible: null` 表示尚无本轮真机结果。[真机回归与回退记录](docs/manager-33355.md)

## 发布候选与复现验证

从 `main` 运行 `release`，将成功的 `main` 打包运行 ID 填入 `run_id`。候选包使用默认官方 Manager `33355`，包含 APK、UAPI、启动镜像和来源验证报告。`publication=draft` 保存 GitHub 预发布草稿。`publication=stable` 还需要填写成功的 `comparison_run_id`，并提交与该镜像和 APK 对应的完整真机验收记录。 [真机验收与原厂恢复记录格式](docs/validation.md#33314-device-acceptance)

下载后将 `pixel5-boot-bundle.tar.gz`、`release-verification.json` 和 `SHA256SUMS.txt` 放在同一目录。Python 与 OpenSSL 可用时，可在 Windows 或 Linux 上复核压缩包、原厂 boot、AVB 和内部证据。实验版加 `--profile redfin-up1a-231105-001-b2-susfs`。

```bash
python tools/verify_release_archive.py --directory <目录>
```

要验证二进制复现，在相同提交执行两次 `build-and-pack`，分别选 `runner_slot=repro-a` 和 `repro-b`，并留空 `baseline_run_id`。两个 run 成功后，选 `compare` 并填写两个运行 ID，下载内核、boot、符号表和配置的比对报告。

## 本地快速检查

```bash
python3 tools/verify_project.py --json
python3 -m compileall -q tools tests
python3 -m unittest discover -s tests -v
```

完整内核编译需要 Linux x86_64、约 30 GiB 可用空间和工作流列出的依赖。更详细的构建约束与验证边界见 [开发说明](docs/development.md) 和 [真机验证记录](docs/validation.md)。
