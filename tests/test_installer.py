import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest
import zipfile
import gzip
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "module"
EVIDENCE = ROOT.parent / "platform-tools/ota-check-20261117-173of9v4"
STOCK = ROOT.parent / "platform-tools/run-tEBgAQ4C/boot-input.img"
PATCHED = ROOT.parent / "marble-susfs240-bakasu35341/boot-marble-lineage24-20261124-bakasu35341-susfs240-test.img"
OLD = EVIDENCE.parent / "boot-marble-lineage24-bakasu-susfs230.img"
STOCK_SHA = "d9c64e399e6330f1aedb8fc71ede19fb6bfc9849d8a125cb1e3dc31854fad196"
PATCHED_SHA = "f4231f3c09f73b697e3e26772d5c54c2f3a03b0df112b9880c0a79cb8acfd835"
ZIP = ROOT / "dist/marble-boot-bakasu-susfs240-v0.4.5-test.zip"
PACKER = ROOT / "build/boot-image-host"
OLD_SHA = "8778c0369725616232266fb9e247624fffb8024faaa6293eafd1f71c4875ca51"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# The fake devices are ordinary temporary files. No real /dev or Android data is used.
MOCK = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
p = Path(os.environ["TEST_STATE"])
s = json.loads(p.read_text())
kind = Path(sys.argv[0]).name
a = sys.argv[1:]
def save():
    p.write_text(json.dumps(s))
def done(text="", code=0):
    if text: print(text)
    sys.exit(code)
if kind == "getprop":
    done({"ro.product.device": s.get("device", "marble"),
          "ro.lineage.version": s.get("build", "24.0-20261110-NIGHTLY-marble"),
          "ro.boot.slot_suffix": "_a" if s["current"] == 0 else "_b",
          "ro.build.version.sdk": "37"}[a[0]])
if kind in ("svc", "reboot"):
    s.setdefault("reboots", []).append([kind] + a)
    save()
    done(code=1 if kind == "svc" and s.get("fail_svc") else 0)
if kind == "id":
    done("0")
if kind == "service":
    code = int(a[2])
    s["calls"].append(code)
    save()
    if code not in (1,2,3,4,6,7): done("MUTATING CALL FORBIDDEN", 99)
    value = {1:s["active"], 2:s["current"], 3:2, 4:s.get("merge", 0),
             6:1, 7:1}[code]
    done("Result: Parcel( 00000000 %08x '........')" % value)
if kind == "snapshot":
    suffix = "_a" if s["current"] == 0 else "_b"
    done("Update state: " + s.get("snapshot", "unverified") +
         "\\nCurrent slot: " + suffix +
         "\\nBoot indicator: booting from source slot")
cmd, args = a[0], a[1:]
if cmd == "blockdev":
    op, name = args
    if op == "--getsize64": done(str(Path(name).stat().st_size))
    if op == "--getro": done(str(s["ro"]))
    if op == "--setrw":
        if s.get("fail_setrw"): done("injected setrw failure", 1)
        s["ro"] = 0
    elif op == "--setro": s["ro"] = 1
    else: done("unexpected blockdev call", 99)
    save()
    done()
if cmd == "dd":
    opts = dict(x.split("=",1) for x in args if "=" in x)
    if opts.get("of") == s["target"]:
        s["writes"] += 1
        save()
        if s.get("fail_restore") and s["writes"] > 1:
            done("injected restore failure", 1)
        if s.get("fail_write") and s["writes"] == 1:
            with open(opts["if"], "rb") as src, open(opts["of"], "r+b") as dst:
                dst.write(src.read(4096))
            done("injected partial write", 1)
if cmd == "sha256sum" and args[0] == s["target"]:
    if s.get("fail_readback") and s["writes"] == 1 and not s.get("readback_failed"):
        s["readback_failed"] = True
        save()
        done("0" * 64 + "  " + args[0])
os.execvp(cmd, [cmd] + args)
"""


class InstallerTests(unittest.TestCase):
    def test_payload_is_susfs_240_and_matches_provenance(self):
        provenance = json.loads((MODULE / "payload/provenance.json").read_text())
        self.assertIn(b"susfs is initialized! version: v2.4.0",
                      (MODULE / "payload/kernel").read_bytes())
        self.assertEqual(sha(MODULE / "payload/kernel"), provenance["kernel_sha256"])
        self.assertEqual(provenance["susfs_commit"],
                         "6f9968f20f0afa11a21f40ed159262c3b3881c73")
        self.assertTrue(provenance["kernel_verification"]["susfs_isolated_process_fix_verified"])
        self.assertTrue(provenance["kernel_verification"]["latest_susfs_common_patch_verified"])
        self.assertTrue(provenance["kernel_verification"]["compile_time_symbol_filter_selfcheck_passed"])
        self.assertEqual(provenance["bakasu_driver_version"], 35341)
        self.assertEqual(provenance["bakasu_commit"], "5a0e8dd6cbfe62690d8060a3c3e98d35fe686eac")
        self.assertIn(b"v1.0.0-5a0e8dd6-dirty", (MODULE / "payload/kernel").read_bytes())
        self.assertIn("versionCode=12", (MODULE / "module.prop").read_text())

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="marble-boot-test-", dir="/tmp/opencode")
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.bin = self.work / "bin"
        self.bin.mkdir()
        for name in ("busybox", "getprop", "service", "snapshot", "svc", "reboot", "id"):
            path = self.bin / name
            path.write_text(MOCK)
            path.chmod(0o755)
        self.blocks = self.work / "blocks"
        self.blocks.mkdir()
        self.run = self.work / "run"
        self.run.mkdir()
        self.post = self.work / "postinstall"
        self.post.write_text("true")
        self.state = self.work / "state.json"
        self.shared = self.work / "shared"
        self.shared.mkdir()
        self.boot_id = self.work / "boot-id"
        self.boot_id.write_text("test-boot-id\n")
        self.write_state(current=1, active=0)

    def write_state(self, **extra):
        data = {"current": 1, "active": 0, "ro": 1, "writes": 0, "calls": [],
                "target": str(self.blocks / "boot_a")}
        if self.state.exists():
            data.update(json.loads(self.state.read_text()))
        data.update(extra)
        self.state.write_text(json.dumps(data))

    def shell(self, code):
        assignments = {
            "MODDIR": MODULE, "BB": self.bin / "busybox", "BOOTDIR": self.blocks,
            "SERVICE": self.bin / "service", "SNAPSHOT": self.bin / "snapshot",
            "POSTINSTALL": self.post, "DATA": self.work / "data", "RUN": self.run,
            "PACKER": PACKER, "SOURCE_SHA": OLD_SHA, "STOCK_SHA": STOCK_SHA,
            "PATCHED_SHA": PATCHED_SHA,
            "SHARED_ROOT": self.shared, "STORAGE": self.shared / "MarbleBootInstaller",
            "BOOT_ID": self.boot_id, "POWER": self.bin / "svc", "REBOOT": self.bin / "reboot",
            "ROLLBACK_IMAGE": self.run / "boot-input.img",
            "CANDIDATE_IMAGE": self.run / "boot-patched.img",
        }
        script = "set -eu\nMODDIR=" + shlex.quote(str(MODULE)) + '\n. "$MODDIR/lib.sh"\n'
        script += "".join(f"{k}={shlex.quote(str(v))}\n" for k, v in assignments.items())
        script += code
        env = dict(os.environ, TEST_STATE=str(self.state),
                   MARBLE_TEST_STORAGE=str(self.shared),
                   PATH=str(self.bin) + os.pathsep + os.environ["PATH"])
        return subprocess.run(["sh"], input=script, text=True, capture_output=True,
                              env=env, timeout=120)

    def setup_slots(self, current=1):
        target = self.blocks / ("boot_a" if current else "boot_b")
        source = self.blocks / ("boot_b" if current else "boot_a")
        shutil.copyfile(STOCK, target)
        shutil.copyfile(OLD, source)
        self.write_state(current=current, active=1-current, target=str(target))
        return target, source

    def prepare_flash(self):
        target, source = self.setup_slots()
        shutil.copyfile(STOCK, self.run / "boot-input.img")
        shutil.copyfile(PATCHED, self.run / "boot-patched.img")
        return target, source

    def test_exact_repack(self):
        result = self.shell(f"repack {shlex.quote(str(STOCK))} \"$RUN/boot-patched.img\"")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sha(self.run / "boot-patched.img"), PATCHED_SHA)
        self.assertEqual(sha(STOCK), STOCK_SHA)

    def test_repack_preserves_the_callers_selected_path(self):
        selected = str(self.shared / "selected boot.img")
        result = self.shell(f"input={shlex.quote(selected)}\n"
                            f"repack {shlex.quote(str(STOCK))} \"$RUN/boot-patched.img\"\n"
                            'printf "SELECTED:%s\\n" "$input"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SELECTED:" + selected, result.stdout)

    def test_invalid_and_truncated_inputs_rejected(self):
        bad = self.work / "bad.img"
        for size in (4096, 201326592):
            with bad.open("wb") as stream:
                stream.truncate(size)
            result = self.shell(f'repack {shlex.quote(str(bad))} "$RUN/rejected.img"')
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((self.run / "rejected.img").exists())
    def test_already_bundled_kernel_is_idempotent(self):
        patched = PATCHED
        result = self.shell(f'repack {shlex.quote(str(patched))} "$RUN/idempotent.img"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sha(self.run / "idempotent.img"), PATCHED_SHA)

    def test_previous_35285_kernel_is_rejected_without_changing_input(self):
        previous = ROOT.parent / "marble-susfs240-bakasu35285/boot-marble-lineage24-20261124-bakasu35285-susfs240-test.img"
        previous_sha = "13210ef57d3d8e482464c477aa81e695db48c7535e937ffa43b6a6cf17b563ad"
        self.assertEqual(sha(previous), previous_sha)
        output = self.run / "updated.img"
        result = self.native("patch", previous, MODULE/"payload/kernel",
                             MODULE/"payload/stock.config", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Kernel source/release changed", result.stderr)
        self.assertFalse(output.exists())
        self.assertEqual(sha(previous), previous_sha)

    def test_december_1_stock_repack_and_previous_35285_rejection(self):
        saved = ROOT.parent / "platform-tools/ota-nomount-check-20261202-192355/run-CmrtFgD8"
        artifacts = ROOT.parent / "marble-susfs240-bakasu35341"
        verified = json.loads((artifacts/"verification.json").read_text())["december_1_fixture"]
        candidate = artifacts/verified["candidate"]
        self.assertEqual(sha(candidate), verified["patched_boot_sha256"])
        for filename, expected in (
            ("boot-input.img", "bb7e4f863a033e3286bf3fbe74470f6de2d259ab1ddb7e063de92edb29904623"),
            ("boot-patched.img", "2c2a6fa9fc39b6f29bfea37541279c08769d173edb38ac403886760ddb92afcd"),
        ):
            with self.subTest(source=filename):
                source = saved/filename
                self.assertEqual(sha(source), expected)
                output = self.run/filename
                result = self.native("patch", source, MODULE/"payload/kernel",
                                     MODULE/"payload/stock.config", output)
                if filename == "boot-input.img":
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(sha(output), verified["patched_boot_sha256"])
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Kernel source/release changed", result.stderr)
                    self.assertFalse(output.exists())
                self.assertEqual(sha(source), expected)

    def test_previous_35293_kernel_is_rejected_without_changing_input(self):
        previous = ROOT.parent / "marble-susfs240-bakasu35293/boot-marble-lineage24-20261201-bakasu35293-susfs240-test.img"
        previous_sha = "59e7cbc485d124bb782947171088d50331eff3558b51a61babe181ee5153fe09"
        self.assertEqual(sha(previous), previous_sha)
        output = self.run/"rejected-35293.img"
        result = self.native("patch", previous, MODULE/"payload/kernel",
                             MODULE/"payload/stock.config", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Kernel source/release changed", result.stderr)
        self.assertFalse(output.exists())
        self.assertEqual(sha(previous), previous_sha)

    def test_previous_35294_kernel_is_rejected_without_changing_input(self):
        previous = ROOT.parent / "marble-susfs240-bakasu35294/boot-marble-lineage24-20261201-bakasu35294-susfs240-test.img"
        previous_sha = "8fb91a014eeaeb546bf2ee686091a7f22af21ee055e6eeef9c6e0ac16ad7f8c5"
        self.assertEqual(sha(previous), previous_sha)
        output = self.run/"rejected-35294.img"
        result = self.native("patch", previous, MODULE/"payload/kernel",
                             MODULE/"payload/stock.config", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Kernel source/release changed", result.stderr)
        self.assertFalse(output.exists())
        self.assertEqual(sha(previous), previous_sha)

    def test_previous_35306_kernel_is_rejected_without_changing_input(self):
        previous = ROOT.parent / "marble-susfs240-bakasu35306/boot-marble-lineage24-20261201-bakasu35306-susfs240-test.img"
        previous_sha = "f04238a5f33378c236944c44ca864da285086570ec84b83c4c7e7053f7976218"
        self.assertEqual(sha(previous), previous_sha)
        output = self.run/"rejected-35306.img"
        result = self.native("patch", previous, MODULE/"payload/kernel",
                             MODULE/"payload/stock.config", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Kernel source/release changed", result.stderr)
        self.assertFalse(output.exists())
        self.assertEqual(sha(previous), previous_sha)

    def test_existing_output_not_overwritten(self):
        dest = self.run / "existing.img"
        dest.write_text("keep user file")
        result = self.shell(f'repack {shlex.quote(str(STOCK))} "$RUN/existing.img"')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(dest.read_text(), "keep user file")

    def test_ota_slot_directions_and_no_setters(self):
        for current in (0, 1):
            target, source = self.setup_slots(current)
            result = self.shell('ota_context\nprintf "%s\\n%s\\n" "$TARGET" "$SOURCE"')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), [str(target), str(source)])
            self.assertEqual(json.loads(self.state.read_text())["writes"], 0)

    def test_ota_rejections_do_not_write(self):
        target, source = self.setup_slots()
        original_source = sha(source)
        for override in (
            {"active": 1},
            {"snapshot": "none"},
            {"merge": 3},
            {"build": "different-ROM"},
            {"device": "wrong"},
        ):
            self.write_state(active=0, snapshot="unverified", merge=0,
                             build="24.0-20261110-NIGHTLY-marble", device="marble")
            self.write_state(**override)
            result = self.shell("ota_context")
            self.assertNotEqual(result.returncode, 0, override)
            self.assertEqual(sha(target), STOCK_SHA)
            self.assertEqual(sha(source), original_source)
            self.assertEqual(json.loads(self.state.read_text())["writes"], 0)

    def test_ota_context_has_no_source_build_date_allowlist(self):
        self.setup_slots()
        self.write_state(build="24.0-20261201-NIGHTLY-marble")
        result = self.shell("ota_context")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.state.read_text())["writes"], 0)

    def test_changed_target_after_preparation_rejected(self):
        target, _ = self.setup_slots()
        result = self.shell('ota_context\nexpected_current=$CURRENT\n' +
                            f"printf x | dd of={shlex.quote(str(target))} bs=1 conv=notrunc 2>/dev/null\n" +
                            "ota_context\nverify_prepared_target")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(self.state.read_text())["writes"], 0)

    def test_flash_success_changes_only_target_and_restores_readonly(self):
        target, source = self.prepare_flash()
        source_hash = sha(source)
        result = self.shell("ota_context\nflash_target")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("TARGET_BOOT_VERIFIED", result.stdout)
        self.assertEqual(sha(target), PATCHED_SHA)
        self.assertEqual(sha(source), source_hash)
        state = json.loads(self.state.read_text())
        self.assertEqual((state["ro"], state["writes"]), (1, 1))

    def test_partial_write_and_bad_readback_restore_stock(self):
        for failure in ("fail_write", "fail_readback"):
            target, source = self.prepare_flash()
            self.write_state(writes=0, ro=1, fail_write=False, fail_readback=False,
                             readback_failed=False)
            self.write_state(**{failure: True})
            source_hash = sha(source)
            result = self.shell("ota_context\nflash_target")
            self.assertNotEqual(result.returncode, 0, failure)
            self.assertIn("ROLLBACK_VERIFIED", result.stdout, result.stdout + result.stderr)
            self.assertEqual(sha(target), STOCK_SHA)
            self.assertEqual(sha(source), source_hash)
            state = json.loads(self.state.read_text())
            self.assertEqual((state["ro"], state["writes"]), (1, 2))

    def test_write_protection_failure_does_not_write(self):
        target, _ = self.prepare_flash()
        self.write_state(fail_setrw=True)
        result = self.shell("ota_context\nflash_target")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(sha(target), STOCK_SHA)
        self.assertEqual(json.loads(self.state.read_text())["writes"], 0)

    def test_already_patched_ota_target_is_not_written_again(self):
        target, _ = self.prepare_flash()
        shutil.copyfile(self.run/"boot-patched.img", target)
        shutil.copyfile(target, self.run/"boot-input.img")
        result = self.shell("STOCK_SHA=$PATCHED_SHA\nota_context\nflash_target")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("already patched", result.stdout)
        state = json.loads(self.state.read_text())
        self.assertEqual((state["ro"], state["writes"]), (1, 0))

    def test_original_writable_flag_preserved(self):
        target, _ = self.prepare_flash()
        self.write_state(ro=0)
        result = self.shell("ota_context\nflash_target")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(sha(target), PATCHED_SHA)
        self.assertEqual(json.loads(self.state.read_text())["ro"], 0)

    def test_rollback_failure_is_reported_without_false_success(self):
        _, source = self.prepare_flash()
        original_source = sha(source)
        self.write_state(fail_write=True, fail_restore=True)
        result = self.shell("ota_context\nflash_target")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ROLLBACK_FAILED: DO NOT REBOOT", result.stderr)
        self.assertNotIn("ROLLBACK_VERIFIED", result.stdout)
        self.assertNotIn("TARGET_BOOT_VERIFIED", result.stdout)
        self.assertEqual(sha(source), original_source)
        self.assertEqual(json.loads(self.state.read_text())["ro"], 1)

    def test_corrupt_candidate_does_not_open_target_for_writing(self):
        target, _ = self.prepare_flash()
        with (self.run / "boot-patched.img").open("r+b") as stream:
            stream.write(b"X")
        result = self.shell("ota_context\nflash_target")
        self.assertNotEqual(result.returncode, 0)
        state = json.loads(self.state.read_text())
        self.assertEqual((state["ro"], state["writes"]), (1, 0))
        self.assertEqual(sha(target), STOCK_SHA)

    def test_missing_postinstall_does_not_write(self):
        target, _ = self.setup_slots()
        self.post.write_text("false")
        result = self.shell("ota_context")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(sha(target), STOCK_SHA)
        self.assertEqual(json.loads(self.state.read_text())["writes"], 0)

    def test_lock_excludes_another_process(self):
        data = self.work / "data"
        data.mkdir()
        with (data / ".lock").open("w") as stream:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
            result = self.shell("acquire_lock")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Another operation", result.stderr)
        self.assertEqual(self.shell("acquire_lock").returncode, 0)

    def test_run_uses_shared_storage_not_private_state(self):
        result = self.shell('acquire_lock\ncreate_run\nprintf "%s\\n" "$RUN"')
        self.assertEqual(result.returncode, 0, result.stderr)
        run = Path(result.stdout.strip())
        self.assertEqual(run.parent, self.shared / "MarbleBootInstaller")
        self.assertTrue(run.is_dir())
        self.assertEqual(list((self.work / "data").iterdir()), [self.work / "data/.lock"])

    def test_shared_storage_symlink_rejected(self):
        (self.shared / "MarbleBootInstaller").symlink_to(self.run, target_is_directory=True)
        result = self.shell("create_run")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlinked", result.stderr)
        self.assertEqual(list(self.run.iterdir()), [])

    def test_reboot_needs_receipt_and_current_verified_target(self):
        target, source = self.prepare_flash()
        shutil.copyfile(PATCHED, target)
        result = self.shell("acquire_lock\nreboot_after_ota")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("reboots", json.loads(self.state.read_text()))
        result = self.shell("acquire_lock\nota_context\nrecord_reboot_ready\nreboot_after_ota")
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads(self.state.read_text())
        self.assertEqual(state["reboots"], [["svc", "power", "reboot"]])
        self.assertEqual(state["writes"], 0)
        self.assertEqual(sha(source), OLD_SHA)

    def test_reboot_matches_bakasu_fallback(self):
        target, _ = self.prepare_flash()
        shutil.copyfile(PATCHED, target)
        self.write_state(fail_svc=True)
        result = self.shell("acquire_lock\nota_context\nrecord_reboot_ready\nreboot_after_ota")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.state.read_text())["reboots"],
                         [["svc", "power", "reboot"], ["reboot"]])

    def test_reboot_rejects_stale_boot_or_changed_ota(self):
        target, _ = self.prepare_flash()
        shutil.copyfile(PATCHED, target)
        result = self.shell("acquire_lock\nota_context\nrecord_reboot_ready")
        self.assertEqual(result.returncode, 0, result.stderr)
        for kind in ("boot", "target", "snapshot", "slot"):
            self.boot_id.write_text("test-boot-id\n")
            shutil.copyfile(PATCHED, target)
            self.write_state(snapshot="unverified", current=1, active=0)
            if kind == "boot":
                self.boot_id.write_text("new-boot-id\n")
            elif kind == "target":
                target.write_bytes(b"changed")
            elif kind == "snapshot":
                self.write_state(snapshot="none")
            else:
                self.write_state(current=0, active=1)
            result = self.shell("acquire_lock\nreboot_after_ota")
            self.assertNotEqual(result.returncode, 0, kind)
            self.assertNotIn("reboots", json.loads(self.state.read_text()), kind)

    def sealed(self, stock, candidate, *command):
        return self.native("with-images", stock, candidate, MODULE / "payload/kernel",
                           MODULE / "payload/stock.config", *command)

    def test_sealed_images_survive_shared_file_changes_and_reject_writes(self):
        stock, candidate = self.run / "stock.img", self.run / "candidate.img"
        shutil.copyfile(STOCK, stock)
        shutil.copyfile(PATCHED, candidate)
        check = """
import fcntl, hashlib, os, sys
from pathlib import Path
Path(sys.argv[1]).write_bytes(b"shared rollback replaced")
Path(sys.argv[2]).write_bytes(b"shared candidate replaced")
for key, digest in (("ROLLBACK_IMAGE", sys.argv[3]), ("CANDIDATE_IMAGE", sys.argv[4])):
    path = os.environ[key]
    with open(path, "rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == digest
    fd = os.open(path, os.O_RDWR)
    assert fcntl.fcntl(fd, fcntl.F_GET_SEALS) == 15
    try:
        os.write(fd, b"X")
    except PermissionError:
        pass
    else:
        raise AssertionError("sealed image is writable")
    os.close(fd)
print("SEALED_IMAGES_VERIFIED")
"""
        result = self.sealed(stock, candidate, sys.executable, "-c", check,
                             str(stock), str(candidate), STOCK_SHA, PATCHED_SHA)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SEALED_IMAGES_VERIFIED", result.stdout)

    def test_shared_candidate_must_be_exact_repack_not_just_valid_avb(self):
        future = self.variant()
        valid_but_different = self.work / "different.img"
        result = self.native("patch", future, MODULE / "payload/kernel",
                             MODULE / "payload/stock.config", valid_but_different)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.sealed(STOCK, valid_but_different, "/bin/echo", "WRITER_STARTED")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("WRITER_STARTED", result.stdout)
        self.assertIn("does not match", result.stderr)

    def test_shared_images_reject_symlinks_and_truncation_before_writer(self):
        bad = self.run / "bad.img"
        bad.symlink_to(STOCK)
        for kind in ("symlink", "truncated"):
            if kind == "truncated":
                bad.unlink()
                bad.write_bytes(b"truncated")
            result = self.sealed(bad, PATCHED, "/bin/echo", "WRITER_STARTED")
            self.assertNotEqual(result.returncode, 0, kind)
            self.assertNotIn("WRITER_STARTED", result.stdout)

    def full_backend(self, *args):
        installed = self.work / "installed"
        if not installed.exists():
            shutil.copytree(MODULE, installed)
            overrides = {
                "BB": self.bin / "busybox", "BOOTDIR": self.blocks,
                "SERVICE": self.bin / "service", "SNAPSHOT": self.bin / "snapshot",
                "POSTINSTALL": self.post, "DATA": self.work / "data",
                "SHARED_ROOT": self.shared, "STORAGE": self.shared / "MarbleBootInstaller",
                "BOOT_ID": self.boot_id, "POWER": self.bin / "svc", "REBOOT": self.bin / "reboot",
                "PACKER": PACKER,
            }
            with (installed / "lib.sh").open("a") as stream:
                stream.write("\n" + "".join(f"{k}={shlex.quote(str(v))}\n"
                                           for k, v in overrides.items()))
            (installed / "SHA256SUMS").write_text("".join(
                f"{sha(p)}  {p.relative_to(installed)}\n" for p in sorted(installed.rglob("*"))
                if p.is_file() and p.name not in ("SHA256SUMS", "INSTALL_SHA256SUMS", "customize.sh")))
        return subprocess.run(["sh", str(installed / "bootctl.sh"), *args], text=True,
                              capture_output=True, timeout=120,
                              env=dict(os.environ, TEST_STATE=str(self.state),
                                       MARBLE_TEST_STORAGE=str(self.shared),
                                       PATH=str(self.bin) + os.pathsep + os.environ["PATH"]))

    def test_full_ota_shared_backups_and_explicit_reboot(self):
        target, source = self.setup_slots()
        result = self.full_backend("install-after-ota", "I_UNDERSTAND_BOOT_WRITE")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OTA_INSTALL_VERIFIED", result.stdout)
        self.assertEqual(sha(target), PATCHED_SHA)
        self.assertEqual(sha(source), OLD_SHA)
        runs = list((self.shared / "MarbleBootInstaller").glob("run-*"))
        self.assertEqual(len(runs), 1)
        self.assertEqual(sha(runs[0] / "boot-input.img"), STOCK_SHA)
        self.assertEqual(sha(runs[0] / "boot-current-backup.img"), OLD_SHA)
        self.assertEqual(sha(runs[0] / "boot-patched.img"), PATCHED_SHA)
        self.assertEqual({p.name for p in (self.work / "data").iterdir()},
                         {".lock", "reboot-ready"})
        self.assertNotIn("reboots", json.loads(self.state.read_text()))
        result = self.full_backend("reboot-after-ota")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("reboots", json.loads(self.state.read_text()))
        result = self.full_backend("reboot-after-ota", "I_UNDERSTAND_REBOOT")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.state.read_text())["reboots"],
                         [["svc", "power", "reboot"]])

    def test_full_ota_failure_restores_target_and_never_offers_reboot(self):
        target, source = self.setup_slots()
        result = self.full_backend("install-after-ota")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(self.state.read_text())["writes"], 0)
        data = self.work / "data"
        data.mkdir()
        (data / "reboot-ready").write_text("stale success\n")
        self.write_state(fail_readback=True)
        result = self.full_backend("install-after-ota", "I_UNDERSTAND_BOOT_WRITE")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ROLLBACK_VERIFIED", result.stdout)
        self.assertNotIn("OTA_INSTALL_VERIFIED", result.stdout)
        self.assertFalse((data / "reboot-ready").exists())
        self.assertEqual(sha(target), STOCK_SHA)
        self.assertEqual(sha(source), OLD_SHA)
        self.assertEqual(json.loads(self.state.read_text())["ro"], 1)
        result = self.full_backend("reboot-after-ota", "I_UNDERSTAND_REBOOT")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("reboots", json.loads(self.state.read_text()))

    def test_full_file_patch_leaves_no_private_or_shared_work_images(self):
        selected = self.shared / "selected.img"
        shutil.copyfile(STOCK, selected)
        result = self.full_backend("patch-file", str(selected))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(sha(self.shared / "boot-patched.img"), PATCHED_SHA)
        self.assertEqual(list((self.shared / "MarbleBootInstaller").iterdir()), [])
        self.assertEqual({p.name for p in (self.work / "data").iterdir()}, {".lock"})
        self.assertNotIn("reboots", json.loads(self.state.read_text()))

    def test_zip_checksums_permissions_and_no_boot_hooks(self):
        with zipfile.ZipFile(ZIP) as archive:
            self.assertIsNone(archive.testzip())
            names = set(archive.namelist())
            checked = {}
            for manifest in ("SHA256SUMS", "INSTALL_SHA256SUMS"):
                checked[manifest] = set()
                for line in archive.read(manifest).decode().splitlines():
                    digest, name = line.split(maxsplit=1)
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest)
                    checked[manifest].add(name)
            self.assertEqual(checked["INSTALL_SHA256SUMS"], names - {"INSTALL_SHA256SUMS"})
            self.assertEqual(checked["SHA256SUMS"],
                             names - {"INSTALL_SHA256SUMS", "SHA256SUMS", "customize.sh"})
            self.assertTrue({"module.prop", "bin/boot-image", "webroot/index.html"} <= names)
            for name in ("service.sh", "post-fs-data.sh", "boot-completed.sh", "system.prop",
                         "action.sh", "profile.sh", "payload/header", "payload/footer"):
                self.assertNotIn(name, names)
            self.assertFalse(any(n.startswith(("zygisk/", "system/")) for n in names))
            self.assertEqual((archive.getinfo("bin/boot-image").external_attr >> 16) & 0o777, 0o755)
        for script in MODULE.glob("*.sh"):
            subprocess.run(["sh", "-n", str(script)], check=True)

    def test_installed_checksums_survive_customize_cleanup_and_detect_damage(self):
        installed = self.work / "installed"
        with zipfile.ZipFile(ZIP) as archive:
            archive.extractall(installed)
        subprocess.run(["sha256sum", "-c", "INSTALL_SHA256SUMS"], cwd=installed,
                       check=True, capture_output=True)
        (installed / "customize.sh").unlink()  # Same cleanup as the BakaSU installer.
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=installed,
                       check=True, capture_output=True)
        with (installed / "payload/stock.config").open("r+b") as stream:
            stream.write(b"X")
        result = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=installed,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("payload/stock.config: FAILED", result.stdout)

    def native(self, *args):
        return subprocess.run([str(PACKER), *map(str, args)], capture_output=True, text=True,
                              env=dict(os.environ, MARBLE_TEST_STORAGE=str(self.shared)),
                              timeout=90, umask=0o077)

    def variant(self, name="future.img", kernel=None, ramdisk=None):
        original = STOCK.read_bytes()
        ks, rs = struct.unpack_from("<II", original, 8)
        old_rd = 4096 + ((ks + 4095) // 4096) * 4096
        if kernel is None:
            kernel = original[4096:4096+ks]
        if ramdisk is None:
            ramdisk = original[old_rd:old_rd+rs]
        rd = 4096 + ((len(kernel)+4095)//4096)*4096
        body = rd + ((len(ramdisk)+4095)//4096)*4096
        _, vb_offset, vb_size = struct.unpack_from(">QQQ", original, len(original)-52)
        vb = bytearray(original[vb_offset:vb_offset+vb_size])
        vb = vb.replace(b"46fde670a2", b"futuretest")
        result = bytearray(len(original))
        result[:4096] = original[:4096]
        struct.pack_into("<II", result, 8, len(kernel), len(ramdisk))
        # A future OS patch date, not a whitelisted whole-image hash.
        osv = struct.unpack_from("<I", result, 16)[0]
        struct.pack_into("<I", result, 16, (osv & ~15) | 12)
        result[4096:4096+len(kernel)] = kernel
        result[rd:rd+len(ramdisk)] = ramdisk
        pos = 256 + struct.unpack_from(">Q", vb, 96)[0]
        while struct.unpack_from(">Q", vb, pos)[0] != 2:
            pos += 16 + struct.unpack_from(">Q", vb, pos+8)[0]
        salt_len = struct.unpack_from(">I", vb, pos+60)[0]
        salt = vb[pos+136:pos+136+salt_len]
        struct.pack_into(">Q", vb, pos+16, body)
        vb[pos+136+salt_len:pos+168+salt_len] = hashlib.sha256(salt+result[:body]).digest()
        result[body:body+len(vb)] = vb
        result[-64:] = original[-64:]
        struct.pack_into(">QQ", result, len(result)-52, body, body)
        dest = self.work / name
        dest.write_bytes(result)
        return dest

    def test_future_metadata_is_accepted_and_preserved(self):
        future = self.variant()
        output = self.work / "future-patched.img"
        result = self.native("patch", future, MODULE/"payload/kernel", MODULE/"payload/stock.config", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(sha(output), PATCHED_SHA)
        data = output.read_bytes()
        self.assertIn(b"futuretest", data)
        self.assertEqual(struct.unpack_from("<I", data, 16)[0] & 15, 12)
        check = self.native("check", output, MODULE/"payload/kernel", MODULE/"payload/stock.config")
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_earlier_compatible_image_is_not_restricted_by_date(self):
        output = self.work/"older-patched.img"
        earlier = EVIDENCE.parent/"boot.img"
        result = self.native("patch", earlier, MODULE/"payload/kernel",
                             MODULE/"payload/stock.config", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(sha(output), OLD_SHA, "The earlier fixture must receive the 2.4.0 kernel")
        original, patched = earlier.read_bytes(), output.read_bytes()
        old_ks, old_rs = struct.unpack_from("<II", original, 8)
        new_ks, new_rs = struct.unpack_from("<II", patched, 8)
        self.assertEqual(patched[4096:4096+new_ks], (MODULE/"payload/kernel").read_bytes())
        self.assertEqual(old_rs, new_rs)
        old_rd = 4096 + ((old_ks+4095)//4096)*4096
        new_rd = 4096 + ((new_ks+4095)//4096)*4096
        self.assertEqual(original[old_rd:old_rd+old_rs], patched[new_rd:new_rd+new_rs])
        check = self.native("check", output, MODULE/"payload/kernel", MODULE/"payload/stock.config")
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_incompatible_kernel_and_config_are_rejected(self):
        image = STOCK.read_bytes()
        ks = struct.unpack_from("<I", image, 8)[0]
        kernel = image[4096:4096+ks].replace(b"5.10.269-gki-geff4b40407a1",
                                                  b"5.10.270-gki-geff4b40407a1")
        incompatible = self.variant("incompatible.img", kernel=kernel)
        result = self.native("patch", incompatible, MODULE/"payload/kernel",
                             MODULE/"payload/stock.config", self.work/"bad-output.img")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Kernel source/release changed", result.stderr)
        wrong = self.work/"wrong.config"
        wrong.write_text("wrong configuration")
        result = self.native("check", STOCK, MODULE/"payload/kernel", wrong)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Kernel configuration changed", result.stderr)

    def test_damaged_hash_and_out_of_range_footer_rejected(self):
        for kind in ("body", "footer"):
            image = bytearray(STOCK.read_bytes())
            if kind == "body":
                image[5000] ^= 1
            else:
                struct.pack_into(">Q", image, len(image)-44, 0xffffffffffffffff)
            bad = self.work/f"bad-{kind}.img"
            bad.write_bytes(image)
            result = self.native("patch", bad, MODULE/"payload/kernel",
                                 MODULE/"payload/stock.config", self.work/f"out-{kind}.img")
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((self.work/f"out-{kind}.img").exists())

    def test_non_arm64_kernel_is_rejected_even_with_matching_version_text(self):
        data = STOCK.read_bytes()
        size = struct.unpack_from("<I", data, 8)[0]
        kernel = bytearray(data[4096:4096+size])
        kernel[56] = ord("X")
        bad = self.variant("wrong-architecture.img", kernel=kernel)
        result = self.native("check", bad, MODULE/"payload/kernel", MODULE/"payload/stock.config")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("uncompressed arm64", result.stderr)

    @staticmethod
    def cpio_entry(name, data=b""):
        name = name.encode()+b"\0"
        fields = [0, 0o100644, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name), 0]
        raw = b"070701"+b"".join(f"{v:08x}".encode() for v in fields)+name
        raw += bytes((-len(raw)) % 4)
        raw += data
        return raw+bytes((-len(raw)) % 4)

    def test_lkm_ramdisk_is_not_combined_with_built_in_root(self):
        archive = self.cpio_entry("kernelsu.ko", b"existing LKM")+self.cpio_entry("TRAILER!!!")
        image = self.variant("lkm.img", ramdisk=gzip.compress(archive, mtime=0))
        result = self.native("patch", image, MODULE/"payload/kernel",
                             MODULE/"payload/stock.config", self.work/"double-root.img")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("already has LKM/Magisk", result.stderr)

    def test_single_gzip_ramdisk_accepts_only_zero_padding(self):
        archive = self.cpio_entry("init", b"startup files")+self.cpio_entry("TRAILER!!!")
        for padding in (b"", bytes(16)):
            with self.subTest(padding=len(padding)):
                ramdisk = gzip.compress(archive, mtime=0)+padding
                image = self.variant("single-gzip.img", ramdisk=ramdisk)
                result = self.native("check", image, MODULE/"payload/kernel", MODULE/"payload/stock.config")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_gzip_ramdisk_rejects_additional_data(self):
        first = gzip.compress(self.cpio_entry("init")+self.cpio_entry("TRAILER!!!"), mtime=0)
        second = self.cpio_entry("kernelsu.ko", b"existing LKM")+self.cpio_entry("TRAILER!!!")
        for index, tail in enumerate((gzip.compress(second, mtime=0),
                                      bytes(16)+gzip.compress(second, mtime=0),
                                      second, b"unexpected data")):
            with self.subTest(tail=tail[:20]):
                image = self.variant("extra-gzip-data.img", ramdisk=first+tail)
                output = self.work/f"rejected-gzip-{index}.img"
                result = self.native("patch", image, MODULE/"payload/kernel",
                                     MODULE/"payload/stock.config", output)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Additional gzip ramdisk data", result.stderr)
                self.assertFalse(output.exists())

    def test_picker_and_sibling_export_with_special_filename(self):
        folder = self.shared/"folder's name"
        folder.mkdir()
        selected = folder/"boot's image.img"
        shutil.copyfile(STOCK, selected)
        listing = self.native("list", folder)
        self.assertEqual(listing.returncode, 0, listing.stderr)
        entries = json.loads(listing.stdout)["entries"]
        self.assertEqual(entries[0]["name"], selected.name)
        patched = PATCHED
        exported = self.native("export", patched, selected)
        self.assertEqual(exported.returncode, 0, exported.stderr)
        output = folder/"boot-patched.img"
        self.assertEqual(sha(output), PATCHED_SHA)
        self.assertEqual(output.stat().st_mode & 0o777, 0o644)
        again = self.native("export", patched, selected)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("already exists", again.stderr)
        self.assertEqual(sha(output), PATCHED_SHA)
        self.assertFalse(list(folder.glob(".boot-patched-*.tmp")))

    def test_picker_rejects_storage_escape_and_does_not_follow_links(self):
        outside = self.work/"outside"
        outside.mkdir()
        (self.shared/"escape").symlink_to(outside, target_is_directory=True)
        result = self.native("list", self.shared/"escape")
        self.assertNotEqual(result.returncode, 0)
        listing = self.native("list", self.shared)
        self.assertEqual(listing.returncode, 0)
        self.assertNotIn("escape", [e["name"] for e in json.loads(listing.stdout)["entries"]])


if __name__ == "__main__":
    unittest.main()
