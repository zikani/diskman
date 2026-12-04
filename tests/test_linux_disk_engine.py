"""Unit tests for core.linux_disk_engine real binary partition, filesystem, ISO9660, benchmark, and telemetry APIs."""

import os
import struct
import tempfile
import unittest
import zlib

from core.linux_disk_engine import LinuxDiskEngine, SECTOR_SIZE


class TestLinuxDiskEngine(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.img_path = os.path.join(self.tmpdir.name, "test_disk.img")
        self.img_size = 64 * 1024 * 1024  # 64 MiB
        with open(self.img_path, "wb") as f:
            f.truncate(self.img_size)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_gpt_write_and_parse_roundtrip_crc32_valid(self):
        specs = [
            {
                "name": "Boot",
                "fs_type": "FAT32",
                "start_byte": 1024 * 1024,
                "size_bytes": 16 * 1024 * 1024,
                "type": "Primary",
            },
            {
                "name": "RootFS",
                "fs_type": "EXT4",
                "start_byte": 17 * 1024 * 1024,
                "size_bytes": 32 * 1024 * 1024,
                "type": "Primary",
            },
        ]
        ok = LinuxDiskEngine.write_partition_table(self.img_path, "GPT", specs, self.img_size)
        self.assertTrue(ok)

        parsed = LinuxDiskEngine.parse_partition_table(self.img_path)
        self.assertEqual(parsed["table_type"], "GPT")
        self.assertEqual(len(parsed["partitions"]), 2)
        self.assertEqual(parsed["partitions"][0]["name"], "Boot")
        self.assertEqual(parsed["partitions"][1]["name"], "RootFS")
        self.assertEqual(parsed["partitions"][0]["start_byte"], 1024 * 1024)

        # Verify Protective MBR signature & primary GPT header CRC32
        with open(self.img_path, "rb") as f:
            mbr = f.read(512)
            gpt_hdr = bytearray(f.read(512))
            self.assertEqual(mbr[510:512], b"\x55\xAA")
            self.assertEqual(bytes(gpt_hdr[0:8]), b"EFI PART")
            stored_crc = struct.unpack_from("<I", gpt_hdr, 16)[0]
            struct.pack_into("<I", gpt_hdr, 16, 0)
            calc_crc = zlib.crc32(bytes(gpt_hdr[:92])) & 0xFFFFFFFF
            self.assertEqual(stored_crc, calc_crc)

    def test_mbr_write_and_parse_roundtrip(self):
        specs = [
            {
                "name": "Data",
                "fs_type": "NTFS",
                "start_byte": 1024 * 1024,
                "size_bytes": 24 * 1024 * 1024,
                "active": True,
                "type": "Primary",
            }
        ]
        ok = LinuxDiskEngine.write_partition_table(self.img_path, "MBR", specs, self.img_size)
        self.assertTrue(ok)

        parsed = LinuxDiskEngine.parse_partition_table(self.img_path)
        self.assertEqual(parsed["table_type"], "MBR")
        self.assertEqual(len(parsed["partitions"]), 1)
        self.assertTrue(parsed["partitions"][0]["bootable"])
        self.assertEqual(parsed["partitions"][0]["start_byte"], 1024 * 1024)

    def test_format_and_inspect_ext4_fat32_ntfs_exfat(self):
        offset = 1024 * 1024
        size = 20 * 1024 * 1024
        LinuxDiskEngine.write_partition_table(
            self.img_path,
            "GPT",
            [{"name": "Vol", "fs_type": "EXT4", "start_byte": offset, "size_bytes": size}],
            self.img_size,
        )

        # EXT4 superblock inspect + fsck check
        ok, msg = LinuxDiskEngine.format_partition_slice(
            self.img_path, offset, size, "EXT4", label="LinuxVol", cluster_size=4096
        )
        self.assertTrue(ok, msg)
        meta = LinuxDiskEngine.inspect_filesystem_metadata(self.img_path, offset_bytes=offset)
        self.assertTrue(meta["available"])
        self.assertIn(meta["fs_type"], ("EXT4", "EXT3", "EXT2"))
        self.assertEqual(meta["bytes_per_sector"], SECTOR_SIZE)
        self.assertEqual(meta["cluster_size_bytes"], 4096)

        chk_ok, chk_msg = LinuxDiskEngine.check_filesystem_slice(self.img_path, offset, size, "EXT4")
        self.assertTrue(chk_ok, chk_msg)

        # NTFS VBR
        ok, _ = LinuxDiskEngine.format_partition_slice(
            self.img_path, offset, size, "NTFS", label="WinVol", cluster_size=8192
        )
        self.assertTrue(ok)
        ntfs_meta = LinuxDiskEngine.inspect_filesystem_metadata(self.img_path, offset_bytes=offset)
        self.assertEqual(ntfs_meta["fs_type"], "NTFS")
        self.assertEqual(ntfs_meta["cluster_size_bytes"], 8192)

        # FAT32 VBR
        ok, _ = LinuxDiskEngine.format_partition_slice(
            self.img_path, offset, size, "FAT32", label="EFI", cluster_size=4096
        )
        self.assertTrue(ok)
        fat_meta = LinuxDiskEngine.inspect_filesystem_metadata(self.img_path, offset_bytes=offset)
        self.assertEqual(fat_meta["fs_type"], "FAT32")

        # EXFAT VBR
        ok, _ = LinuxDiskEngine.format_partition_slice(
            self.img_path, offset, size, "EXFAT", label="Media", cluster_size=4096
        )
        self.assertTrue(ok)
        ex_meta = LinuxDiskEngine.inspect_filesystem_metadata(self.img_path, offset_bytes=offset)
        self.assertEqual(ex_meta["fs_type"], "exFAT")

    def test_build_iso9660_image_has_pvd_and_el_torito(self):
        iso_path = os.path.join(self.tmpdir.name, "rescue.iso")
        ok, msg = LinuxDiskEngine.build_iso9660_image(iso_path, label="DISKMAN_RESCUE")
        self.assertTrue(ok, msg)
        self.assertTrue(os.path.exists(iso_path))
        self.assertGreater(os.path.getsize(iso_path), 16 * 2048)

        with open(iso_path, "rb") as f:
            f.seek(16 * 2048)
            pvd = f.read(2048)
            self.assertEqual(pvd[0], 1)
            self.assertEqual(pvd[1:6], b"CD001")
            bvd = f.read(2048)
            self.assertEqual(bvd[0], 0)
            self.assertIn(b"EL TORITO SPECIFICATION", bvd)

    def test_real_benchmark_returns_measured_throughput(self):
        bench = LinuxDiskEngine.run_real_benchmark(self.img_path, sample_mb=1)
        self.assertTrue(bench["available"], bench.get("reason"))
        self.assertGreater(bench["seq_read_mb_s"], 0.0)
        self.assertGreater(bench["seq_write_mb_s"], 0.0)
        self.assertGreater(bench["iops_read"], 0)
        self.assertGreaterEqual(bench["avg_latency_ms"], 0.0)

    def test_smart_probe_never_returns_fabricated_metrics_when_unavailable(self):
        probe = LinuxDiskEngine.probe_smart_and_temp("/dev/nonexistent_disk_xyz")
        self.assertFalse(probe.available)
        self.assertIsNone(probe.temperature_c)
        self.assertEqual(probe.health_status, "Unavailable")
        self.assertEqual(probe.attributes, [])


if __name__ == "__main__":
    unittest.main()
