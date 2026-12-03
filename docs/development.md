# Development

Compilation uses Linux x86_64 and Google's pinned clang-r416183b toolchain. The packer also works on macOS. Use a new empty build workspace for each build.

Install the packages listed in `.github/workflows/build.yml`, then run from the project root:

```bash
python3 tools/sync_sources.py --workspace .work/sources --jobs 4
python3 tools/build.py --workspace .work --output artifacts --jobs 2
```

Plan for at least 30 GiB of free storage and enough memory for stock CFI/LTO linking; the exact peak has not yet been measured. The workflow frees preinstalled SDK directories on its disposable hosted runner. No cleanup command runs on users' machines.

`sync_sources.py` checks out the locked Google repositories in parent-before-child order and reproduces manifest linkfiles. The source workspace must be empty. Before compiling, the builder checks each checkout's root and commit, detects tracked edits, and validates the manifest links.

`build.py` first uses the config extracted from the exact stock boot, then integrates the pinned Next commit. The six Linux files patched are fs/exec.c, fs/open.c, fs/read_write.c, fs/stat.c, kernel/reboot.c, and drivers/input/input.c. The read hook matches the pinned `void ksu_handle_sys_read(unsigned int fd)` prototype, and the fstat return hook extends init.rc size for the injected daemon service. Exec hooks cover native execve/execveat and the shared compat entry point. The reboot hook allows the manager to obtain the driver descriptor. Input hooks provide Next safe mode support.

The extracted config contains Google's internal absolute path for `CONFIG_UNUSED_KSYMS_WHITELIST`. The build generates the same redbull whitelist from the pinned `android/abi_gki_aarch64_redbull` source list and replaces that path with the current output directory. `CONFIG_TRIM_UNUSED_KSYMS` remains enabled for both baseline and Next.

The kernel release string is kept equal to stock because vendor modules check vermagic. This is accompanied by independent symbol CRC checks; the release string alone is not evidence of compatibility. Baseline-to-Next comparison checks every baseline export, including symbols used by modules outside vendor_boot. Local packing additionally checks the real module imports in the user's stock vendor_boot.

Next's stock Kbuild backports SELinux accessors and path_umount. It also attempted to insert `filter_count` into struct seccomp. This profile keeps the stock 4.19 `put_seccomp_filter` path, where that counter is not used, so the accompanying patch omits the insertion. Do not apply this patch to newer kernels or a source tree that lacks `put_seccomp_filter`.

Build metadata pins the reported Next version to the commit count of the selected legacy commit (30000 + 3017 + 289 = 33306); no history fetch occurs during make. The version tag identifies the custom integration. The expected official manager signature remains unchanged.

If a compile or ABI check fails, inspect the log before changing flags. Disabling CFI, changing stock module structures, or overriding import CRC checks changes the compatibility contract and requires a different profile/deployment strategy.

When updating sources, regenerate the full source lock, config/image hashes and patches, run tooling CI, then perform full kernel compilation and device validation. Preserve the matching Manager UAPI version and official signature; the Manager release, APK, embedded arm64 `ksud`, certificate and minimum kernel contract are pinned separately in `sources/manager.lock.json`. Manager v3.4.2 / 33355 uses UAPI 5 and requires kernel version 33188 or later; this profile provides kernel 33306 / UAPI 5. The older v3.4.0 release APK 33294 uses UAPI 4. Mark hardware status as untested until a real device has passed the published checks.

`build.py` pins `SOURCE_DATE_EPOCH`, `KBUILD_BUILD_TIMESTAMP`, build user, host and build number to remove volatile kernel version metadata. It checks the pinned KernelSU Next source for the Manager certificate size, certificate hash and UAPI before compilation. Artifact schema 2 records the build identity, the Google source lock and the Manager compatibility contract.

Build, baseline reuse and boot packing share the same complete checksum, stock-config, kernel-config, source-lock and ABI checks. Both artifact schemas require the original Google source lock. Actions also checks that `builder_revision` matches the selected build run. New local artifacts record whether the builder checkout has uncommitted changes. Failed builds can upload logs and reports under a separate diagnostics name. To verify a downloaded build before using it, run `python3 tools/artifact.py --artifact-dir <directory> --profile <profile>`.

Keep build outputs separate from the source tree. Source validation permits the manifest's nested repositories, linkfiles and lock snapshot. It rejects other untracked entries, including ignored files inside the repositories. To update a Manager release, add its official APK metadata to the Manager catalog and let CI verify it with Android SDK Build Tools. A change of default Manager does not invalidate an existing artifact whose kernel and Manager UAPI and signer contract still match.

The local packer requires lz4 and openssl. It uses avbtool 1.2.0 and the publicly distributed test signing key from the pinned Google build-tools repository. See `tools/vendor/README.md` for provenance and the Windows temporary-file compatibility patch. The packer reads stock AVB metadata without writing the user's image, preserves rollback index, salt and build properties, and verifies both the signature and salted payload hash before writing the new image. The AVB signature is a test signature for unlocked devices. A footerless image can temporarily boot yet fail normal boot on the tested Pixel 5.
