"""Offline tests for the JEDEC-ID decode and probe output formatting.

No hardware needed: the database and formatting helpers are pure code.
"""

import unittest

from yafflasher.chips.spi_nor_ids import MANUFACTURERS, SpiNorID


class TestSpiNorIDs(unittest.TestCase):
    def test_w25q128_decode(self) -> None:
        cid = SpiNorID(bytes.fromhex("ef4018"))
        self.assertEqual(cid.manufacturer_name, "Winbond")
        self.assertEqual(cid.part_name, "W25Q128")
        self.assertEqual(cid.capacity_bytes, 16 * 1024 * 1024)
        self.assertEqual(cid.capacity_human, "16 MiB")

    def test_w25q80_decode(self) -> None:
        # 1 MiB chip: capacity_id 0x14 == 2^20 bytes
        cid = SpiNorID(bytes.fromhex("ef4014"))
        self.assertEqual(cid.part_name, "W25Q80")
        self.assertEqual(cid.capacity_bytes, 1024 * 1024)
        self.assertEqual(cid.capacity_human, "1 MiB")

    def test_w25q20_decode_uses_0x12_density(self) -> None:
        # 256 KiB part: capacity_id 0x12 == 2^18 bytes
        cid = SpiNorID(bytes.fromhex("ef4012"))
        self.assertEqual(cid.part_name, "W25Q20")
        self.assertEqual(cid.capacity_bytes, 256 * 1024)
        self.assertEqual(cid.capacity_human, "256 KiB")

    def test_unknown_capacity_id_generic(self) -> None:
        cid = SpiNorID(bytes.fromhex("efab55"))
        self.assertIsNone(cid.part_name)
        self.assertIsNone(cid.capacity_bytes)
        self.assertEqual(cid.capacity_human, "unknown capacity")

    def test_unknown_manufacturer(self) -> None:
        cid = SpiNorID(bytes.fromhex("ff4018"))
        self.assertIn("unknown (0xff)", cid.manufacturer_name)

    def test_gigadevice(self) -> None:
        cid = SpiNorID(bytes.fromhex("c84018"))
        self.assertEqual(cid.manufacturer_name, "GigaDevice")
        self.assertEqual(cid.part_name, "GD25Q128")
        self.assertEqual(cid.capacity_bytes, 16 * 1024 * 1024)

    def test_micron_n25q(self) -> None:
        cid = SpiNorID(bytes.fromhex("20ba18"))
        self.assertEqual(cid.manufacturer_name, "Micron/Numonyx/ST")
        self.assertEqual(cid.part_name, "N25Q128")
        self.assertEqual(cid.capacity_bytes, 16 * 1024 * 1024)

    def test_str_includes_key_facts(self) -> None:
        s = str(SpiNorID(bytes.fromhex("ef4018")))
        self.assertIn("W25Q128", s)
        self.assertIn("Winbond", s)
        self.assertIn("ef 40 18", s)
        self.assertIn("16 MiB", s)

    def test_sst25vf_parts(self) -> None:
        # Real SST JEDEC IDs (non-log2 capacity codes); see issue: the
        # database must not invent uniform capacity IDs.
        cid = SpiNorID(bytes.fromhex("bf258d"))
        self.assertEqual(cid.part_name, "SST25VF040B")
        self.assertEqual(cid.capacity_bytes, 512 * 1024)
        cid = SpiNorID(bytes.fromhex("bf254b"))
        self.assertEqual(cid.part_name, "SST25VF064C")
        self.assertEqual(cid.capacity_bytes, 8 * 1024 * 1024)

    def test_non_3byte_raises(self) -> None:
        with self.assertRaises(ValueError):
            SpiNorID(b"\xef\x40")

    def test_manufacturer_table_sane(self) -> None:
        for mid, name in MANUFACTURERS.items():
            self.assertTrue(0 <= mid <= 0xFF)
            self.assertTrue(name)


if __name__ == "__main__":
    unittest.main()
