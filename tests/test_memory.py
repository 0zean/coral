"""ProcessMemory's read contract, against a fake address space (no real process is opened)."""

import unittest

import pymem.exception

from tests.fakes import FakeTarget
from utils.memory import MemoryReadError, ProcessMemory
from utils.structs import Vec3

BASE = 0x7FF6_0000_0000


class ReadContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.target = FakeTarget()
        self.target.map(BASE, 0x100)
        self.mem = ProcessMemory(self.target)

    def test_scalars_decode_little_endian(self) -> None:
        self.target.poke(BASE, "i", -2)
        self.target.poke(BASE + 4, "B", 255)
        self.target.poke(BASE + 8, "f", 1.5)
        self.target.poke(BASE + 16, "Q", 0x0000_7FF6_1234_5678)

        self.assertEqual(self.mem.read_i32(BASE), -2)
        self.assertEqual(self.mem.read_u8(BASE + 4), 255)
        self.assertEqual(self.mem.read_f32(BASE + 8), 1.5)
        self.assertEqual(self.mem.read_ptr(BASE + 16), 0x0000_7FF6_1234_5678)

    def test_u8_does_not_read_neighbouring_bytes(self) -> None:
        self.target.poke(BASE, "BBBB", 3, 0xAA, 0xBB, 0xCC)
        self.assertEqual(self.mem.read_u8(BASE), 3)

    def test_pointer_is_unsigned(self) -> None:
        self.target.poke(BASE, "Q", 0xFFFF_FFFF_FFFF_FFF0)
        self.assertEqual(self.mem.read_ptr(BASE), 0xFFFF_FFFF_FFFF_FFF0)

    def test_null_pointer_is_data_not_failure(self) -> None:
        self.assertEqual(self.mem.read_ptr(BASE + 0x20), 0)

    def test_struct_and_bytes(self) -> None:
        self.target.poke(BASE, "fff", 1.0, 2.0, 3.0)
        v = self.mem.read_struct(BASE, Vec3)
        self.assertEqual((v.x, v.y, v.z), (1.0, 2.0, 3.0))
        self.assertEqual(len(self.mem.read_bytes(BASE, 64)), 64)

    def test_every_read_raises_coral_error_on_unmapped_memory(self) -> None:
        unmapped = BASE + 0x1000
        reads = {
            "read_i32": lambda: self.mem.read_i32(unmapped),
            "read_u8": lambda: self.mem.read_u8(unmapped),
            "read_f32": lambda: self.mem.read_f32(unmapped),
            "read_ptr": lambda: self.mem.read_ptr(unmapped),
            "read_struct": lambda: self.mem.read_struct(unmapped, Vec3),
            "read_bytes": lambda: self.mem.read_bytes(unmapped, 64),
        }
        for name, read in reads.items():
            with self.subTest(name), self.assertRaises(MemoryReadError) as caught:
                read()
            self.assertEqual(caught.exception.address, unmapped)
            self.assertNotIsInstance(caught.exception, pymem.exception.PymemError)

    def test_partial_read_raises(self) -> None:
        with self.assertRaises(MemoryReadError):
            self.mem.read_bytes(BASE + 0xF8, 16)  # last 8 bytes mapped, next 8 not

    def test_out_of_range_address_fails_before_reaching_backend(self) -> None:
        # ctypes would wrap these (2**64 + 5 -> 5) and read a different address
        for address in (-8, (1 << 64) - 4, (1 << 64) + BASE):
            with self.subTest(hex(address)), self.assertRaises(MemoryReadError):
                self.mem.read_ptr(address)
        self.assertEqual(sum(self.target.reads.values()), 0)

    def test_highest_readable_address_reaches_backend(self) -> None:
        with self.assertRaises(MemoryReadError):
            self.mem.read_ptr((1 << 64) - 8)  # in range, so it is the backend that refuses it
        self.assertEqual(self.target.reads[(1 << 64) - 8], 1)

    def test_non_read_backend_errors_propagate_unchanged(self) -> None:
        class ClosedBackend:
            def read_bytes(self, address: int, length: int) -> bytes:
                raise pymem.exception.ProcessError("You must open a process before calling this method")

        mem = ProcessMemory(ClosedBackend())
        with self.assertRaises(pymem.exception.ProcessError):
            mem.read_i32(BASE)

    def test_short_read_from_backend_is_a_read_failure(self) -> None:
        class ShortBackend:
            def read_bytes(self, address: int, length: int) -> bytes:
                return b"\x00" * (length - 1)

        with self.assertRaises(MemoryReadError):
            ProcessMemory(ShortBackend()).read_ptr(BASE)

    def test_empty_read_past_the_address_space_fails(self) -> None:
        with self.assertRaises(MemoryReadError):
            self.mem.read_bytes(1 << 64, 0)
        self.assertEqual(sum(self.target.reads.values()), 0)


class LifecycleTest(unittest.TestCase):
    def test_backend_without_a_handle_is_not_alive_and_closes_quietly(self) -> None:
        mem = ProcessMemory(FakeTarget())
        self.assertFalse(mem.is_alive())
        mem.close()
        mem.close()


if __name__ == "__main__":
    unittest.main()
