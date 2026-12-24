#!/usr/bin/env python3
"""Build the kernel payload and the host/Android boot-image helper."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent
STOCK = ROOT.parent / "platform-tools/dec22-ota-20261222/boot-input.img"
PATCHED = ROOT.parent / "marble-susfs240-bakasu35341-dec22/boot-marble-lineage24-20261222-bakasu35341-susfs240-test.img"
STOCK_SHA = "18ab01efad3a489adeaa17ca9499cf9cd3792f7f31b74e758c4ade8bbe4a44ba"
PATCHED_SHA = "a2c8369d0530269302355acf1500c43e3986aa34f9a181afd02a1edbf64b65e1"
KERNEL_SHA = "08effaccdbc937e897bead1710005aa81339fc7d34da216cefac60572c16d903"
SIZE = 201326592
NDK = Path("/home/ddy/build/opencode-home/android-ndk/android-ndk-r27c")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    artifacts = ROOT.parent / "marble-susfs240-bakasu35341-dec22"
    verification = json.loads((artifacts / "verification.json").read_text())
    assert verification["bakasu_driver_version"] == 35341
    assert verification["bakasu_commit"] == "5a0e8dd6cbfe62690d8060a3c3e98d35fe686eac"
    assert verification["susfs_commit"] == "6f9968f20f0afa11a21f40ed159262c3b3881c73"
    assert verification["susfs_v2_4_0_guards_verified"]
    assert verification["susfs_patch_added_lines_present"] == 2804
    assert verification["compile_time_symbol_filter_selfcheck_passed"]
    assert verification["patched_boot_sha256"] == PATCHED_SHA
    assert verification["kernel_sha256"] == KERNEL_SHA
    patches = json.loads((artifacts / "patches.sha256.json").read_text())
    for name, expected in patches.items():
        assert digest((artifacts / name).read_bytes()) == expected
    stock, patched = STOCK.read_bytes(), PATCHED.read_bytes()
    assert len(stock) == len(patched) == SIZE
    assert digest(stock) == STOCK_SHA and digest(patched) == PATCHED_SHA
    for image in (stock, patched):
        assert image[:8] == b"ANDROID!" and struct.unpack_from("<I", image, 40)[0] == 4
        assert struct.unpack_from("<I", image, 1580)[0] == 0
        assert image[-64:-60] == b"AVBf"
    sk, sr = struct.unpack_from("<II", stock, 8)
    pk, pr = struct.unpack_from("<II", patched, 8)
    sp = 1 + (sk + 4095) // 4096
    pp = 1 + (pk + 4095) // 4096
    assert sr == pr and stock[sp * 4096:sp * 4096 + sr] == patched[pp * 4096:pp * 4096 + pr]
    expected_header = bytearray(stock[:4096])
    struct.pack_into("<I", expected_header, 8, pk)
    assert patched[:4096] == expected_header
    kernel = patched[4096:4096 + pk]
    assert digest(kernel) == KERNEL_SHA
    payload = ROOT / "module/payload"
    payload.mkdir(exist_ok=True)
    (payload / "kernel").write_bytes(kernel)
    stock_kernel = stock[4096:4096+sk]
    marker = stock_kernel.index(b"IKCFG_ST")
    config = zlib.decompressobj(31).decompress(stock_kernel[marker+8:])
    assert config.startswith(b"#") and len(config) < 512*1024
    (payload / "stock.config").write_bytes(config)
    vendor = ROOT / "third_party/lz4"
    source = json.loads((vendor / "provenance.json").read_text())
    for name, expected in source["files"].items():
        assert digest((vendor / name).read_bytes()) == expected
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    tools = NDK / "toolchains/llvm/prebuilt/linux-x86_64/bin"
    cc = tools / "aarch64-linux-android26-clang"
    cxx = tools / "aarch64-linux-android26-clang++"
    assert cc.is_file() and cxx.is_file(), "Android NDK r27c is required."
    binary = ROOT / "module/bin"
    binary.mkdir(exist_ok=True)
    for compiler, linker, suffix, output in [
        ("gcc", "g++", "host", build / "boot-image-host"),
        (str(cc), str(cxx), "android", binary / "boot-image"),
    ]:
        obj = build / f"lz4-{suffix}.o"
        subprocess.run([compiler, "-O2", "-fPIC", "-c", str(vendor / "lz4.c"),
                        "-o", str(obj)], check=True)
        cmd = [linker, "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
               "-fstack-protector-strong", "-D_FORTIFY_SOURCE=2",
               "-I", str(vendor), str(ROOT / "native/boot_image.cpp"), str(obj),
               "-lz", "-Wl,-z,relro,-z,now", "-o", str(output)]
        if suffix == "android":
            cmd += ["-static-libstdc++", "-fPIE", "-pie"]
        subprocess.run(cmd, check=True)
        output.chmod(0o755)
    checked = build / "self-check.img"
    assert not checked.exists(), "Move the previous build/self-check.img before rebuilding."
    subprocess.run([str(build / "boot-image-host"), "patch", str(STOCK),
                    str(payload / "kernel"), str(payload / "stock.config"), str(checked)], check=True)
    assert digest(checked.read_bytes()) == PATCHED_SHA
    checked.unlink()
    # These generated, date-specific v0.1 resources are no longer used.
    for name in ("header", "vbmeta-block", "footer"):
        (payload / name).unlink(missing_ok=True)
    (ROOT / "module/profile.sh").unlink(missing_ok=True)
    licenses = ROOT / "module/licenses"
    licenses.mkdir(exist_ok=True)
    (licenses / "LZ4.txt").write_bytes((vendor / "LICENSE").read_bytes())
    provenance = {
        "stock_boot_sha256": STOCK_SHA, "patched_boot_sha256": PATCHED_SHA,
        "kernel_sha256": KERNEL_SHA, "kernel_source_commit": "c8a438af4960ec4e41c6d5f6eb442f5d2d0cd1f0",
        "bakasu_commit": "5a0e8dd6cbfe62690d8060a3c3e98d35fe686eac",
        "bakasu_driver_version": 35341,
        "susfs_commit": "6f9968f20f0afa11a21f40ed159262c3b3881c73",
        "lz4_source": source,
        "native_source_sha256": digest((ROOT / "native/boot_image.cpp").read_bytes()),
        "compatibility_patches_sha256": patches,
        "kernel_verification": verification,
        "ndk_version": "r27c",
        "notes": ["BakaSU driver 35341 is built from official stable upstream v1.0.0; SUSFS remains 2.4.0 at the December 18 revision.",
                    "Kernel sources, config, integration patches, and verification are in ../marble-susfs240-bakasu35341-dec22/.",
                  "No kernel compilation or private device configuration is included.",
                  "Input images are checked automatically; no release-date/SHA-256 allowlist.",
                  "Kernel source release and configuration must match the bundled kernel's baseline.",
                  "AVB algorithm NONE only; authentication is never silently stripped.",
                  "Local testing only; obtain full corresponding modified kernel source before redistribution."],
    }
    (payload / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    module = ROOT / "module"
    files = sorted(p for p in module.rglob("*")
                   if p.is_file() and p.name not in {"SHA256SUMS", "INSTALL_SHA256SUMS"})
    # BakaSU removes customize.sh after installation; runtime checks must not require it.
    sums = "".join(f"{digest(p.read_bytes())}  {p.relative_to(module).as_posix()}\n"
                   for p in files if p.name != "customize.sh")
    (module / "SHA256SUMS").write_text(sums)
    files.append(module / "SHA256SUMS")
    install_sums = "".join(f"{digest(p.read_bytes())}  {p.relative_to(module).as_posix()}\n"
                           for p in files)
    (module / "INSTALL_SHA256SUMS").write_text(install_sums)
    files.append(module / "INSTALL_SHA256SUMS")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    target = dist / "marble-boot-bakasu-susfs240-v0.4.6.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(files):
            item = zipfile.ZipInfo(path.relative_to(module).as_posix(), (2026, 12, 24, 0, 0, 0))
            item.create_system = 3
            executable = path.suffix == ".sh" or path == binary / "boot-image"
            item.external_attr = (0o100755 if executable else 0o100644) << 16
            item.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(item, path.read_bytes())
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
        assert not any(n.startswith(("system/", "zygisk/", "META-INF/")) for n in archive.namelist())
    (dist / "SHA256SUMS").write_text(f"{digest(target.read_bytes())}  {target.name}\n")
    print(target)
    print((dist / "SHA256SUMS").read_text(), end="")


if __name__ == "__main__":
    main()
