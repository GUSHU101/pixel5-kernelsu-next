"""Pack a local stock boot only after checking stock module import CRCs."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from artifact import verify_release
from common import (PROFILE_ID, STOCK_VENDOR_MODULE_COUNT, boot_parts, cpio_entries, digest, module_versions,
                    profile, replace_kernel, symvers)
from avb_boot import regenerate_footer


def check_vendor_modules(vendor: bytes, symbols: dict[str, str], p: dict) -> int:
    if len(vendor) < 4096 or vendor[:8] != b"VNDRBOOT":
        raise ValueError("Not a vendor_boot image")
    version, page_size = struct.unpack_from("<II", vendor, 8)
    ramdisk_size = struct.unpack_from("<I", vendor, 24)[0]
    if version != 3 or page_size != 4096 or page_size + ramdisk_size > len(vendor):
        raise ValueError("Unexpected vendor_boot header")
    if not shutil.which("lz4"):
        raise ValueError("lz4 is required: macOS 'brew install lz4'; Linux 'sudo apt install lz4'")
    decoded = subprocess.run(["lz4", "-d", "-c"],
                             input=vendor[page_size:page_size + ramdisk_size],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout
    count, mismatches = 0, []
    for name, data in cpio_entries(decoded):
        if not name.endswith(".ko"):
            continue
        imports, release = module_versions(data)
        if release != p["kernel_release"]:
            raise ValueError(f"Stock module kernel release differs: {name}")
        count += 1
        for symbol, expected in imports.items():
            if symbols.get(symbol) != expected:
                mismatches.append({"module": name, "symbol": symbol,
                                   "stock_crc": expected, "built_crc": symbols.get(symbol)})
    if count != STOCK_VENDOR_MODULE_COUNT:
        raise ValueError(f"Expected {STOCK_VENDOR_MODULE_COUNT} stock modules, found {count}")
    if mismatches:
        raise ValueError(f"Stock module CRC mismatches ({len(mismatches)}): {mismatches[:12]}")
    return count


def pack(stock_dir: Path, artifact: Path, output: Path, p: dict) -> dict:
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Packing output directory already exists: {output}")
    info = verify_release(artifact, p)
    boot_path, vendor_path = stock_dir / "stock-boot.img", stock_dir / "stock-vendor_boot.img"
    for path, key in ((boot_path, "stock_boot_sha256"), (vendor_path, "stock_vendor_boot_sha256")):
        if digest(path) != p[key]:
            raise ValueError(f"Wrong factory image or damaged file: {path.name}; expected {p['firmware']}")
    stock = boot_path.read_bytes()
    if len(stock) != p["boot_partition_size"]:
        raise ValueError("Stock boot partition size mismatch")
    count = check_vendor_modules(vendor_path.read_bytes(), symvers(artifact / "Module.symvers"), p)
    kernel = (artifact / "Image.lz4").read_bytes()
    kernel_sha256 = hashlib.sha256(kernel).hexdigest()
    if kernel_sha256 != info["files"]["Image.lz4"]:
        raise ValueError("Image.lz4 changed during packing")
    patched, avb_report = regenerate_footer(boot_path, replace_kernel(stock, kernel))
    new_kernel, new_ramdisk = boot_parts(patched)
    if new_kernel != kernel or new_ramdisk != boot_parts(stock)[1]:
        raise ValueError("Boot round-trip verification failed")
    name = f"boot-{p['id']}-ksun.img"
    report = {"profile": p["id"], "firmware": p["firmware"], "output": name,
              "sha256": hashlib.sha256(patched).hexdigest(),
              "stock_boot_sha256": p["stock_boot_sha256"],
              "stock_vendor_boot_sha256": p["stock_vendor_boot_sha256"],
              "input_kernel_sha256": kernel_sha256,
              "builder_revision": info.get("builder_revision"),
              "builder_dirty": info.get("builder_dirty"),
              "stock_module_count_checked": count, "ramdisk_preserved": True,
              "vendor_boot_preserved": True, "original_avb_metadata_removed": True,
              "hardware_tested": info["hardware_tested"], **avb_report}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".pixel5-pack-", dir=output.parent) as temporary:
        stage = Path(temporary) / "packed"
        stage.mkdir()
        (stage / name).write_bytes(patched)
        report_path = stage / "packing-report.json"
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        (stage / "SHA256SUMS.txt").write_text(
            f"{report['sha256']}  {name}\n{digest(report_path)}  {report_path.name}\n",
            encoding="ascii")
        if output.exists() or output.is_symlink():
            raise FileExistsError(f"Packing output directory already exists: {output}")
        stage.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--stock-dir", type=Path, required=True)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(pack(args.stock_dir.resolve(), args.artifact_dir.resolve(),
                              args.output_dir.resolve(), profile(args.profile)), indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Packing stopped: {error}\n")
