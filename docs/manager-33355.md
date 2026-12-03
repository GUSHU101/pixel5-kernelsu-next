# Manager 33355 compatibility record

Target kernel: Pixel 5 `redfin`, KernelSU Next 33306, UAPI 5, built from commit `8869bd768d6650198810f2395c2762fabefc8557`.

## Result

Official KernelSU Next Manager v3.4.2 / 33355 is statically compatible with this kernel:

| Contract | Manager 33355 | Pinned kernel | Result |
| --- | --- | --- | --- |
| UAPI | 5 | 5 | Match |
| Minimum kernel version | 33188 | 33306 | Pass |
| Package | `com.rifsxd.ksunext` | Expected official package | Match |
| Signing certificate SHA-256 | `79e590113c4c4c0c222978e413a5faa801666957b1212a328e46c00c69821bf7` | Same hash compiled by upstream KernelSU Next Kbuild | Match |

The kernel commit remains pinned because it has already passed the Pixel 5 compile, ABI, boot and root checks. Manager 33355 does not require a kernel commit upgrade: its published source still uses UAPI 5 and accepts kernels from version 33188. Changing the legacy 4.19 integration merely to match the Manager's version number would invalidate the existing patches and hardware evidence without improving the compatibility contract.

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

CI compares ioctl values and record layouts compiled from the pinned kernel and Manager source headers. Both 33333 and 33355 match the kernel for 26 ioctl definitions and 27 struct layouts. The 33355 headers declare an optional ADB-only Shell SU feature ID absent from the pinned kernel. The ABI check records that difference separately from mismatches in shared interfaces.

## On-device regression still required

Static verification does not prove runtime behavior. After updating the APK with Android's normal package installer, verify all of the following before treating 33355 as hardware-validated:

1. Manager shows `Working`, kernel `33306-5`, and `Manual hooks`.
2. The existing Superuser allowlist is present and Shell authorization works.
3. `adb shell su -c id` returns UID 0 while SELinux remains Enforcing.
4. Installed modules load, post-fs-data/service scripts finish, and a normal reboot completes.
5. For the SUSFS profile, the matching v1.5.5 module recreates its status file and reports the expected kernel-side version.

For each Manager version, record the exact APK and boot SHA-256, active slot, authorization and revocation results, App Profile changes, and module behavior across reboot. Record cellular, Wi-Fi, Bluetooth, camera, audio and touch results individually.

The earlier physical validation used Manager 33323. Until the checklist above is recorded for 33355, documentation must describe 33355 as statically compatible rather than device-verified.
