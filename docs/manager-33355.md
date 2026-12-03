# Manager 33355 compatibility record

Target kernel: Pixel 5 `redfin`, KernelSU Next 33314, UAPI 5, pinned to [upstream commit `465490a`](https://github.com/KernelSU-Next/KernelSU-Next/commit/465490a26667ba4cf00b3be975a7e28e53978829).

## Result

Official KernelSU Next Manager v3.4.2 / 33355 is statically compatible with this kernel:

| Contract | Manager 33355 | Pinned kernel | Result |
| --- | --- | --- | --- |
| UAPI | 5 | 5 | Match |
| Minimum kernel version | 33188 | 33314 | Pass |
| Package | `com.rifsxd.ksunext` | Expected official package | Match |
| Signing certificate SHA-256 | `79e590113c4c4c0c222978e413a5faa801666957b1212a328e46c00c69821bf7` | Same hash compiled by upstream KernelSU Next Kbuild | Match |

The selected legacy commit adds SELinux policy locking fixes. Its history also includes the ADB-only Shell SU feature used by Manager 33355. The earlier physical boot and root checks apply to KernelSU Next 33306 with Manager 33323.

## Official APK lock

| Field | Value |
| --- | --- |
| Release | [KernelSU Next v3.4.2](https://github.com/KernelSU-Next/KernelSU-Next/releases/tag/v3.4.2) |
| Release commit | `4c706b5938665866ebe16944a481a7b91e3396af` |
| File | `KernelSU_Next_v3.4.2_33355-release.apk` |
| Size | 16,682,167 bytes |
| APK SHA-256 | `774a5511f7034a4930e881114e202319cbdc34c5aaaa5c7c6b6d2902364e4c58` |
| arm64 `libksud.so` SHA-256 | `7794fb0546955e10b3b61a2771b325d52e47ac1d4702970c9a46e3b1667db042` |
| Signing certificate | 998-byte DER certificate; SHA-256 shown above |

The machine-readable catalog is `sources/manager.lock.json`. The tooling CI checks every listed release. Kernel builds check the selected version and kernel contract offline. Boot packing verifies the selected APK using Android SDK Build Tools. `tools/verify_manager.py` checks the APK hash, signer certificate and arm64 daemon, then calls `apksigner verify` and `aapt2 dump badging` when SDK tools are provided.

```bash
python3 tools/verify_manager.py \
  --apk KernelSU_Next_v3.4.2_33355-release.apk \
  --build-tools "$ANDROID_HOME/build-tools/35.0.0"
```

Expected result includes `"apk_signature_verified": true` and `"apk_manifest_verified": true`. `"runtime_compatible": null` records that the verification did not run the APK on a Pixel 5.

## Selecting and retaining a rollback candidate

The catalog also includes [official v3.4.1 / 33333](https://github.com/KernelSU-Next/KernelSU-Next/releases/tag/v3.4.1). Its APK signature, Manifest and UAPI contract pass the same checks. Select 33333 explicitly using `manager_version` in Actions or `--version-code 33333` in the verifier. This selects the APK to verify and pair with boot. Android may reject an in-place downgrade on a device with a newer version installed.

Download the boot package, its checksum manifest and `manager-verification.json` together before Actions retention expires. The report includes the official Manager URL and APK checksum. Keep the verified original boot image for the same firmware for recovery. An existing valid kernel artifact can be repacked with a different listed Manager.

The historical 33323 artifact remains a separate recovery reference. Its upstream run, archive and APK digests are recorded in [the archive lock](../sources/manager-33323.archive.json). Download the `manager` archive from the [upstream Actions run](https://github.com/KernelSU-Next/KernelSU-Next/actions/runs/37513294225) while it is available and retain an unchanged trusted copy. Check the archive digest before extracting and the APK digest before using it.

## ARM64 source ABI

CI compares ARM64 ioctl values, record layouts and shared feature IDs between the pinned kernel and both Manager versions. Manager 33355 and kernel 33314 both declare the ADB-only Shell SU feature ID. The CI report records optional features and shared interface mismatches separately.

## On-device regression

The 33314 standard profile passed the Manager status, Shell authorization and revocation, SELinux Enforcing, and module boot-script checks on one Pixel 5. The [device record](validation.md#33314-device-acceptance) lists the remaining physical checks. To complete device validation, verify the following after installing the official APK:

1. Manager shows `Working`, kernel `33314-5`, and `Manual hooks`.
2. The existing Superuser allowlist is present and Shell authorization works.
3. `adb shell su -c id` returns UID 0 while SELinux remains Enforcing.
4. Installed modules load, post-fs-data/service scripts finish, and a normal reboot completes.
5. For the SUSFS profile, the matching v1.5.5 module recreates its status file and reports the expected kernel-side version.

For each Manager version, record the exact APK and boot SHA-256, active slot, authorization and revocation results, App Profile changes, and module behavior across reboot. Record cellular, Wi-Fi, Bluetooth, camera, audio and touch results individually.

Record these results against the exact kernel build and Manager APK before reporting device compatibility.
