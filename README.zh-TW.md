# Pixel 5 KernelSU Next Builder

[English](README.md) · [简体中文](README.zh-CN.md)

[Pixel 5 刷入與原廠 boot 復原教學（簡體中文）](docs/flashing.zh-CN.md)

使用 GitHub Actions 為 Pixel 5 編譯 KernelSU Next 核心。

## 支援資料

| 項目 | 支援設定 |
| --- | --- |
| 裝置 | Google Pixel 5（`redfin`） |
| 系統 | Google 原廠 Android 14 |
| 韌體 | `UP1A.231105.001.B2` |
| 核心 | `4.19.278-g7b0944645172-ab10812814` |
| KernelSU Next | `v3.4.0-legacy-pixel5` · 33314 · UAPI 5 |
| 管理器 | UAPI 5 · [官方版本目錄](sources/manager.lock.json) |
| 整合方式 | Built-in、manual hooks；保留原廠 CFI/LTO/MODVERSIONS |
| 選用 SUSFS | v1.5.5 NON-GKI／kernel-4.19，實驗 profile（[33306 真機紀錄](docs/susfs-validation.md)） |
| Bootloader | 已解鎖 |
| 驗證狀態 | 33314 標準版已在一部 Pixel 5 驗證開機、Shell root、模組及 Wi‑Fi（[真機紀錄](docs/validation.md)） |

管理器目錄列出預設版本與可選版本。CI 會驗證所有列出的 APK 和 ARM64 介面。核心編譯前會離線檢查所選版本，打包時會驗證所選的 APK。[管理器相容性紀錄](docs/manager-33355.md) 說明目前的真機驗證範圍。

打包工作流程上傳前會驗證完整產物，包含編譯與封裝來源、218 個原廠模組、AVB 簽章，以及官方 APK 和 ARM64 UAPI 報告。發布流程使用預設管理器 33355。穩定版需要兩次獨立編譯的復現報告和對應映像的[真機驗收紀錄](docs/validation.md#33314-device-acceptance)。

僅支援上述裝置與原廠韌體。固定來源版本見[核心 profile](profiles/redfin-up1a-231105-001-b2.json)與[管理器 lock](sources/manager.lock.json)。

## GitHub Actions 使用方式

1. Fork 此儲存庫，並在自己的 Fork 啟用 **Actions**。
2. 開啟 **Actions → Pixel 5 KernelSU Next → Run workflow**。
3. 選擇 `build-and-pack` 一次完成建置和打包，或選 `build` 僅編譯。標準 profile 為 `redfin-up1a-231105-001-b2`，SUSFS 實驗版加 `-susfs`。
4. 等待核心編譯與 ABI 檢查成功。
5. 開啟成功的 run，在 **Artifacts** 下載所選 profile 對應的 `pixel5-<profile>-<run_number>`。

產物包含 `Image.lz4`、ABI 報告、建置資訊與記錄檔。建置失敗時，記錄檔與報告會以 `pixel5-diagnostics-…` 名稱另行上傳。

`baseline_run_id` 留空會重新編譯原廠基準。也可填入自己 Fork 中先前成功的標準 profile run；必須通過來源、雜湊與原廠設定驗證，仍會比對全部原廠匯出 CRC。

SUSFS 產物另含 `ksu_susfs_arm64`、來源 lock 與 `pixel5-susfs-module-v1.5.5.zip`。先啟動相符的 SUSFS 核心，再安裝此免掛載模組。此 profile 停用 SUS_SU 與自動 overlayfs 偽裝；不能保證所有 App 都接受 root 或已解鎖裝置。

`build-and-pack` 在同一個 Job 完成編譯、驗證、打包與上傳。若內核產物已上傳而打包失敗，選 `pack` 並填入該次 `run_id` 和相同 profile，即可重用已驗證的核心。同一入口也提供 `compare` 復現驗證、`release` 候選版、`check` 工具檢查和 `verify-manager` 管理器驗證。 [操作參數](README.zh-CN.md#github-actions-使用方式)

boot 產物附有管理器驗證報告，包含官方 APK 下載網址與雜湊。可用 `manager_version` 指定目錄中的其他版本。安裝 Android SDK Build Tools 35.0.0 後，也能在本機執行相同的簽章與 Manifest 檢查：

```bash
python3 tools/verify_manager.py --download --all-versions \
  --build-tools "$ANDROID_HOME/build-tools/35.0.0"
```
