# Pixel 5 KernelSU Next Builder

[English](README.md) · [简体中文](README.zh-CN.md)

使用 GitHub Actions 為 Pixel 5 編譯 KernelSU Next 核心。

## 支援資料

| 項目 | 支援設定 |
| --- | --- |
| 裝置 | Google Pixel 5（`redfin`） |
| 系統 | Google 原廠 Android 14 |
| 韌體 | `UP1A.231105.001.B2` |
| 核心 | `4.19.278-g7b0944645172-ab10812814` |
| KernelSU Next | `v3.4.0-legacy-pixel5` · 33306 · UAPI 5 |
| 管理器 | [v3.4.2](https://github.com/KernelSU-Next/KernelSU-Next/releases/tag/v3.4.2) · 33355 · UAPI 5 · [相容性紀錄](docs/manager-33355.md) |
| 整合方式 | Built-in、manual hooks；保留原廠 CFI/LTO/MODVERSIONS |
| 選用 SUSFS | v1.5.5 NON-GKI／kernel-4.19；實驗 profile，已在一部裝置驗證開機與基本隱藏（[紀錄](docs/susfs-validation.md)） |
| Bootloader | 已解鎖 |
| 驗證狀態 | 已在一部裝置驗證開機與 ADB root，完整硬體測試待完成（[紀錄](docs/validation.md)） |

**管理器相容性：** 使用官方 `KernelSU_Next_v3.4.2_33355-release.apk`。專案已鎖定並驗證 UAPI 5、最低核心版本、APK 雜湊、arm64 `ksud` 與簽章憑證。現有核心為 33306/UAPI 5，高於 Manager 33355 所需的最低核心版本 33188。靜態相容性已確認，但升級後仍需完成真機回歸。舊 v3.4.0 正式版 APK 33294 使用 UAPI 4，仍不相容。

僅支援上述裝置與原廠韌體。固定來源版本見[核心 profile](profiles/redfin-up1a-231105-001-b2.json)與[管理器 lock](sources/manager.lock.json)。

## GitHub Actions 使用方式

1. Fork 此儲存庫，並在自己的 Fork 啟用 **Actions**。
2. 開啟 **Actions → Build Pixel 5 KernelSU Next → Run workflow**。
3. 選擇已驗證的 `redfin-up1a-231105-001-b2`，或實驗版 `redfin-up1a-231105-001-b2-susfs`，開始執行。
4. 等待核心編譯與 ABI 檢查成功。
5. 開啟成功的 run，在 **Artifacts** 下載所選 profile 對應的 `pixel5-<profile>-<run_number>`。

產物包含 `Image.lz4`、ABI 報告、建置資訊與記錄檔。建置失敗時，記錄檔與報告會以 `pixel5-diagnostics-…` 名稱另行上傳。

`baseline_run_id` 留空會重新編譯原廠基準。也可填入自己 Fork 中先前成功的標準 profile run；必須通過來源、雜湊與原廠設定驗證，仍會比對全部原廠匯出 CRC。

SUSFS 產物另含 `ksu_susfs_arm64`、來源 lock 與 `pixel5-susfs-module-v1.5.5.zip`。先啟動相符的 SUSFS 核心，再安裝此免掛載模組。此 profile 停用 SUS_SU 與自動 overlayfs 偽裝；不能保證所有 App 都接受 root 或已解鎖裝置。

啟動建置時勾選 `pack_boot`，即可在同一次 Actions run 完成編譯、打包與驗證。若打包失敗，可用 **Re-run failed jobs** 重試。若已有成功的建置，執行 **Pack Pixel 5 Boot Image**，填入 build run ID 並選擇相同 profile。打包工作會驗證建置 commit、產物雜湊、原廠模組 CRC、factory image 雜湊與重新產生的 AVB footer。

安裝前可在本機驗證下載的 Manager APK：

```bash
python3 tools/verify_manager.py \
  --apk KernelSU_Next_v3.4.2_33355-release.apk
```
