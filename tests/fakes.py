"""Test doubles for the memory layer. Nothing here opens, reads or touches a real process."""

import struct
from collections import Counter
from dataclasses import fields

import pymem.exception

from utils.offsets import Offsets

ERROR_PARTIAL_COPY = 299


def make_offsets(**values: int) -> Offsets:
    """An Offsets with the given values and 0 for every offset a test does not use."""
    return Offsets(**{f.name: values.get(f.name, 0) for f in fields(Offsets)})


class FakeTarget:
    """Stands in for pymem.Pymem: a sparse, in-process address space of mapped byte ranges.

    Implements `read_bytes(address=, length=)`, the whole backend surface ProcessMemory's reads use. An
    unmapped or partly mapped read raises pymem's MemoryReadError, as the real backend does. There is no
    real process handle, so ProcessMemory's lifecycle methods see a closed process.
    """

    process_handle = None

    def __init__(self) -> None:
        self._regions: dict[int, bytearray] = {}
        self.reads: Counter[int] = Counter()  # address -> number of reads, for asserting read counts

    def map(self, address: int, size: int) -> int:
        """Map `size` zeroed bytes at `address` and return the address."""
        self._regions[address] = bytearray(size)
        return address

    def unmap(self, address: int) -> None:
        del self._regions[address]

    def is_mapped(self, address: int, length: int = 1) -> bool:
        return self._locate(address, length) is not None

    def _locate(self, address: int, length: int) -> tuple[bytearray, int] | None:
        for base, buf in self._regions.items():
            if base <= address and address + length <= base + len(buf):
                return buf, address - base
        return None

    def poke(self, address: int, fmt: str, *values) -> None:
        """Write `values` packed with struct format `fmt` (little-endian) into mapped memory."""
        fmt = "<" + fmt
        found = self._locate(address, struct.calcsize(fmt))
        if found is None:
            raise AssertionError(f"poke into unmapped memory at {address:#x}")
        buf, off = found
        struct.pack_into(fmt, buf, off, *values)

    def read_bytes(self, address: int, length: int) -> bytes:
        self.reads[address] += 1
        found = self._locate(address, length)
        if found is None:
            raise pymem.exception.MemoryReadError(address, length, ERROR_PARTIAL_COPY)
        buf, off = found
        return bytes(buf[off : off + length])
