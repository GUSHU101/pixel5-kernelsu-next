"""Shared validation for the pinned Pixel 5 build and local boot packer."""
from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
PROFILE_ID = "redfin-up1a-231105-001-b2"
STOCK_VENDOR_MODULE_COUNT = 218
STOCK_EXPORT_COUNT = 9115
ARTIFACT_SCHEMA_VERSION = 2
SHA256_RE = re.compile(r"[0-9a-f]{64}")
COMMIT_RE = re.compile(r"[0-9a-f]{40}")
KERNEL_UAPI = 5
KERNEL_MANAGER_CERTIFICATE = {
    "size": 998,
    "sha256": "79e590113c4c4c0c222978e413a5faa801666957b1212a328e46c00c69821bf7",
}
BUILD_IDENTITY = {
    "source_date_epoch": 1694065383,
    "timestamp": "Thu Sep 07 05:43:03 UTC 2023",
    "user": "pixel5",
    "host": "reproducible",
    "version": 1,
}


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def canonical_text(path: Path) -> bytes:
    """Return UTF-8 text with LF endings for cross-platform source locks."""
    data = path.read_bytes()
    if b"\0" in data:
        raise ValueError(f"Expected text file: {path}")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"Expected UTF-8 text file: {path}") from error
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def text_digest(path: Path) -> str:
    return hashlib.sha256(canonical_text(path)).hexdigest()


def relative_posix(value: str, field: str) -> PurePosixPath:
    """Validate a canonical relative path before joining it to any root."""
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value or ":" in value:
        raise ValueError(f"{field} must be a canonical relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or str(path) != value or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"{field} must be a canonical relative POSIX path")
    return path


def repository_file(value: str, field: str, directory: str, suffix: str) -> Path:
    relative = relative_posix(value, field)
    if relative.parts[0] != directory or not value.endswith(suffix):
        raise ValueError(f"{field} must reference {directory}/*{suffix}")
    path = (ROOT / Path(*relative.parts)).resolve()
    if not path.is_relative_to(ROOT.resolve()) or not path.is_file():
        raise ValueError(f"{field} does not reference a project file")
    return path


def source_lock(p: dict) -> dict:
    """Load and validate the complete immutable Google source manifest."""
    path = repository_file(p["source_lock"], "source_lock", "sources", ".lock.json")
    lock = json.loads(path.read_text(encoding="utf-8"))
    if set(lock) != {"manifest_source", "manifest_revision", "projects"}:
        raise ValueError("Google source lock has unexpected fields")
    if (lock["manifest_source"] != "https://android.googlesource.com/kernel/manifest"
            or not COMMIT_RE.fullmatch(lock["manifest_revision"])):
        raise ValueError("Google manifest source is not immutable or trusted")
    if not isinstance(lock["projects"], list) or not lock["projects"]:
        raise ValueError("Google source lock has no projects")

    paths: set[str] = set()
    destinations: set[str] = set()
    for index, project in enumerate(lock["projects"]):
        label = f"projects[{index}]"
        if not isinstance(project, dict) or set(project) != {"path", "url", "revision", "linkfiles"}:
            raise ValueError(f"{label} has unexpected fields")
        project_path = str(relative_posix(project["path"], f"{label}.path"))
        if project_path in paths:
            raise ValueError(f"Duplicate source project path: {project_path}")
        paths.add(project_path)
        if (not isinstance(project["url"], str)
                or not re.fullmatch(r"https://android\.googlesource\.com/[A-Za-z0-9._~/-]+", project["url"])):
            raise ValueError(f"{label}.url is not an allowed Google source URL")
        if not COMMIT_RE.fullmatch(project["revision"]):
            raise ValueError(f"{label}.revision must be an immutable commit")
        if not isinstance(project["linkfiles"], list):
            raise ValueError(f"{label}.linkfiles must be a list")
        for link_index, link in enumerate(project["linkfiles"]):
            link_label = f"{label}.linkfiles[{link_index}]"
            if not isinstance(link, dict) or set(link) != {"dest", "src"}:
                raise ValueError(f"{link_label} has unexpected fields")
            destination = str(relative_posix(link["dest"], f"{link_label}.dest"))
            relative_posix(link["src"], f"{link_label}.src")
            if destination in destinations:
                raise ValueError(f"Duplicate linkfile destination: {destination}")
            destinations.add(destination)

    kernels = [item for item in lock["projects"] if item["path"] == "private/msm-google"]
    if len(kernels) != 1 or kernels[0]["revision"] != p["kernel_revision"]:
        raise ValueError("Google source lock does not match the profile kernel revision")
    return lock


def check_manager_contract_data(p: dict, metadata: dict) -> None:
    if (not isinstance(metadata, dict)
            or metadata.get("uapi_version") != KERNEL_UAPI
            or type(metadata.get("minimum_kernel_version")) is not int
            or not 0 < metadata["minimum_kernel_version"] <= p["next_version"]):
        raise ValueError("Manager requires a different KernelSU Next kernel or UAPI")
    if metadata.get("certificate_sha256") != KERNEL_MANAGER_CERTIFICATE["sha256"]:
        raise ValueError("Manager signing certificate does not match the pinned kernel")


def manager_catalog(p: dict) -> tuple[int, dict[int, dict]]:
    """Read allowed Manager releases independently of the kernel build profile."""
    path = ROOT / "sources" / "manager.lock.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(catalog, dict) or set(catalog) != {
            "schema_version", "repository", "package", "default_version_code", "releases"}
            or catalog["schema_version"] != 3
            or catalog["repository"] != "KernelSU-Next/KernelSU-Next"
            or catalog["package"] != "com.rifsxd.ksunext"
            or not isinstance(catalog["releases"], list)):
        raise ValueError("Manager catalog fields are incomplete or unexpected")
    releases = {}
    fields = {"version_name", "version_code", "commit", "asset_size", "apk_sha256",
              "embedded_ksud_arm64_sha256", "uapi_version", "minimum_kernel_version",
              "certificate_sha256"}
    for entry in catalog["releases"]:
        if not isinstance(entry, dict) or set(entry) != fields:
            raise ValueError("Manager release fields are incomplete or unexpected")
        for key in ("version_code", "asset_size", "uapi_version", "minimum_kernel_version"):
            if type(entry[key]) is not int or entry[key] <= 0:
                raise ValueError(f"Manager {key} must be a positive integer")
        for key in ("apk_sha256", "embedded_ksud_arm64_sha256", "certificate_sha256", "commit"):
            pattern = COMMIT_RE if key == "commit" else SHA256_RE
            if not isinstance(entry[key], str) or not pattern.fullmatch(entry[key]):
                raise ValueError(f"Invalid Manager {key}")
        tag, code = entry["version_name"], entry["version_code"]
        if not isinstance(tag, str) or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag) or code in releases:
            raise ValueError("Invalid or duplicate Manager version")
        check_manager_contract_data(p, entry)
        asset = f"KernelSU_Next_{tag}_{code}-release.apk"
        base_url = f"https://github.com/{catalog['repository']}/releases"
        releases[code] = {**entry, "package": catalog["package"], "asset_name": asset,
                          "asset_url": f"{base_url}/download/{tag}/{asset}",
                          "release_url": f"{base_url}/tag/{tag}",
                          "certificates": [dict(KERNEL_MANAGER_CERTIFICATE)]}
    default = catalog["default_version_code"]
    if type(default) is not int or default not in releases:
        raise ValueError("Manager default version is missing from the catalog")
    return default, releases


def manager_lock(p: dict, version_code: int | None = None) -> dict:
    default, releases = manager_catalog(p)
    code = default if version_code is None else version_code
    if code not in releases:
        raise ValueError(f"Manager {code} is not listed in the compatibility catalog")
    return releases[code]


def manager_metadata(p: dict) -> dict:
    lock = manager_lock(p)
    return {
        "version_name": lock["version_name"],
        "version_code": lock["version_code"],
        "uapi_version": lock["uapi_version"],
        "minimum_kernel_version": lock["minimum_kernel_version"],
        "certificate_sha256": lock["certificates"][0]["sha256"],
    }


def kernel_profile_identity(p: dict) -> dict:
    """Fields that affect the kernel/boot artifact, excluding Manager metadata."""
    if not isinstance(p, dict):
        raise ValueError("Artifact profile must be an object")
    return {key: value for key, value in p.items() if key != "next_manager_release"}


def profile(name: str = PROFILE_ID) -> dict:
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise ValueError("Invalid profile name")
    p = json.loads((ROOT / "profiles" / f"{name}.json").read_text(encoding="utf-8"))
    required = {"id", "device", "model", "firmware", "fingerprint", "kernel_release",
                "scmversion", "kernel_revision", "next_revision", "next_version",
                "next_version_tag", "config", "source_lock",
                "stock_boot_sha256", "stock_vendor_boot_sha256", "boot_partition_size",
                "hardware_validation"}
    if not isinstance(p, dict) or not required.issubset(p) or set(p) - required - {"susfs"}:
        raise ValueError("Profile fields are incomplete or unexpected")
    if p["id"] != name or p["device"] != "redfin":
        raise ValueError("This project currently supports Pixel 5 / redfin only")
    for key in ("kernel_revision", "next_revision"):
        if not isinstance(p[key], str) or not COMMIT_RE.fullmatch(p[key]):
            raise ValueError(f"{key} must be an immutable commit")
    for key in ("stock_boot_sha256", "stock_vendor_boot_sha256"):
        if not isinstance(p[key], str) or not SHA256_RE.fullmatch(p[key]):
            raise ValueError(f"{key} must be a SHA-256 digest")
    for key in ("model", "firmware", "fingerprint", "kernel_release", "scmversion",
                "next_version_tag", "hardware_validation"):
        if not isinstance(p[key], str) or not p[key] or "\0" in p[key]:
            raise ValueError(f"{key} must be a non-empty string")
    if not isinstance(p["next_version"], int) or isinstance(p["next_version"], bool) or p["next_version"] <= 0:
        raise ValueError("next_version must be a positive integer")
    if (not isinstance(p["boot_partition_size"], int)
            or isinstance(p["boot_partition_size"], bool)
            or p["boot_partition_size"] <= 0 or p["boot_partition_size"] % 4096):
        raise ValueError("boot_partition_size must be a positive 4096-byte multiple")
    repository_file(p["config"], "config", "configs", ".config")
    repository_file(p["source_lock"], "source_lock", "sources", ".lock.json")
    source_lock(p)
    if "susfs" in p:
        if (not isinstance(p["susfs"], dict)
                or set(p["susfs"]) != {"source_lock", "revision", "config"}
                or not COMMIT_RE.fullmatch(p["susfs"].get("revision", ""))):
            raise ValueError("SUSFS profile fields are incomplete or unexpected")
        repository_file(p["susfs"]["source_lock"], "susfs.source_lock", "sources", ".lock.json")
        repository_file(p["susfs"]["config"], "susfs.config", "configs", ".config")
        from susfs import sources, config
        sources(p)
        config(p)
    return p


def artifact_file_names(p: dict, schema_version: int = ARTIFACT_SCHEMA_VERSION) -> tuple[str, ...]:
    if schema_version not in (1, ARTIFACT_SCHEMA_VERSION):
        raise ValueError("Unsupported artifact schema")
    names = ("Image.lz4", "Module.symvers", "baseline.Module.symvers", "kernel.config",
             "baseline.config", "System.map", "abi-report.json")
    if schema_version >= 2:
        names += ("source-lock.json",)
    if "susfs" in p:
        names += ("ksu_susfs_arm64", "susfs-source-lock.json")
    return names


def symvers(path: Path) -> dict[str, str]:
    symbols: dict[str, str] = {}
    for line in path.read_text().splitlines():
        fields = line.split()
        if not fields:
            continue
        if len(fields) < 3 or not re.fullmatch(r"0x[0-9a-fA-F]{8}", fields[0]):
            raise ValueError(f"Malformed Module.symvers line: {line!r}")
        crc = fields[0].lower()
        if fields[1] in symbols and symbols[fields[1]] != crc:
            raise ValueError(f"Conflicting CRC for {fields[1]}")
        symbols[fields[1]] = crc
    if not symbols:
        raise ValueError("Module.symvers is empty")
    return symbols


def compare_abi(before: dict[str, str], after: dict[str, str]) -> dict:
    removed = sorted(set(before) - set(after))
    changed = {name: {"stock": crc, "next": after[name]}
               for name, crc in before.items() if name in after and after[name] != crc}
    return {"compatible": not removed and not changed,
            "baseline_symbols": len(before), "next_symbols": len(after),
            "removed": removed, "changed": changed}


def config_values(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("CONFIG_") and "=" in line:
            key, value = line.split("=", 1)
        elif line.startswith("# CONFIG_") and line.endswith(" is not set"):
            key, value = line[2:-11], "n"
        else:
            continue
        if key in values and values[key] != value:
            raise ValueError(f"Conflicting {key} values in {path.name}")
        values[key] = value
    return values


def module_versions(data: bytes) -> tuple[dict[str, str], str]:
    """Read arm64 ELF module import CRCs and vermagic without executing it."""
    if len(data) < 64 or data[:6] != b"\x7fELF\x02\x01":
        raise ValueError("Expected a little-endian ELF64 kernel module")
    if struct.unpack_from("<H", data, 18)[0] != 183:
        raise ValueError("Module is not arm64")
    shoff = struct.unpack_from("<Q", data, 40)[0]
    size, count, string_index = struct.unpack_from("<HHH", data, 58)
    if size != 64 or not count or string_index >= count or shoff + size * count > len(data):
        raise ValueError("Invalid ELF section table")
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * size)
                for i in range(count)]

    def contents(section):
        start, length = section[4:6]
        if start + length > len(data):
            raise ValueError("Truncated ELF section")
        return data[start:start + length]

    names = contents(sections[string_index])
    versions, release = {}, ""
    for section in sections:
        if section[0] >= len(names):
            raise ValueError("Invalid ELF section name")
        name = names[section[0]:].split(b"\0", 1)[0]
        if name not in (b"__versions", b".modinfo"):
            continue
        content = contents(section)
        if name == b"__versions":
            if len(content) % 64:
                raise ValueError("Invalid modversion record size")
            for offset in range(0, len(content), 64):
                crc = struct.unpack_from("<Q", content, offset)[0]
                symbol = content[offset + 8:offset + 64].split(b"\0", 1)[0].decode("ascii")
                versions[symbol] = f"0x{crc:08x}"
        else:
            for item in content.split(b"\0"):
                if item.startswith(b"vermagic="):
                    release = item.decode().split("=", 1)[1].split()[0]
    if not versions or not release:
        raise ValueError("Module lacks version CRCs or vermagic")
    return versions, release


def cpio_entries(data: bytes):
    """Read newc CPIO in memory; never extract paths from an archive."""
    offset = 0
    seen = set()
    while offset + 110 <= len(data):
        if data[offset:offset + 6] != b"070701":
            raise ValueError("Expected newc CPIO")
        fields = [int(data[offset + 6 + i * 8:offset + 14 + i * 8], 16)
                  for i in range(13)]
        length, namesize = fields[6], fields[11]
        if namesize < 1 or offset + 110 + namesize > len(data):
            raise ValueError("Invalid CPIO name")
        raw_name = data[offset + 110:offset + 110 + namesize]
        if raw_name[-1:] != b"\0":
            raise ValueError("Unterminated CPIO name")
        name = raw_name[:-1].decode()
        start = (offset + 110 + namesize + 3) & ~3
        if start + length > len(data):
            raise ValueError("Truncated CPIO data")
        if name == "TRAILER!!!":
            return
        if name in seen:
            raise ValueError(f"Duplicate CPIO entry: {name}")
        seen.add(name)
        yield name, data[start:start + length]
        offset = (start + length + 3) & ~3
    raise ValueError("Missing CPIO trailer")


def boot_parts(data: bytes) -> tuple[bytes, bytes]:
    if len(data) < 4096 or data[:8] != b"ANDROID!":
        raise ValueError("Not an Android boot image")
    if struct.unpack_from("<I", data, 40)[0] != 3:
        raise ValueError("Only Pixel 5 boot header v3 is supported")
    kernel_size, ramdisk_size, _, header_size = struct.unpack_from("<4I", data, 8)
    ramdisk_offset = 4096 + ((kernel_size + 4095) & ~4095)
    if not kernel_size or header_size != 1580 or ramdisk_offset + ramdisk_size > len(data):
        raise ValueError("Invalid boot image sizes")
    return data[4096:4096 + kernel_size], data[ramdisk_offset:ramdisk_offset + ramdisk_size]


def replace_kernel(stock: bytes, kernel: bytes) -> bytes:
    _, ramdisk = boot_parts(stock)
    if not kernel or kernel[:4] not in (b"\x04\x22\x4d\x18", b"\x02\x21\x4c\x18"):
        raise ValueError("Expected Image.lz4; do not use Image.lz4-dtb")
    header = bytearray(stock[:4096])
    struct.pack_into("<I", header, 8, len(kernel))
    payload = bytes(header) + kernel
    payload += bytes((-len(payload)) % 4096)
    payload += ramdisk
    payload += bytes((-len(payload)) % 4096)
    if len(payload) > len(stock) - 4096:
        raise ValueError("Patched image exceeds the partition capacity")
    # The original AVB hash/signature is invalid after changing the kernel.
    # Return an intermediate payload. The packer must regenerate and verify
    # the AVB footer before exporting an image for an unlocked bootloader.
    return payload + bytes(len(stock) - len(payload))
