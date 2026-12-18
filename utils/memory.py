import struct
from ctypes import Structure, sizeof
from typing import TypeVar

import pymem
import pymem.exception
import pymem.process
import win32process
from pymem.ressources.structure import PROCESS

T = TypeVar("T", bound=Structure)

READ_ONLY_ACCESS = PROCESS.PROCESS_VM_READ.value | PROCESS.PROCESS_QUERY_INFORMATION.value
STILL_ACTIVE = 259  # GetExitCodeProcess result for a process that has not exited

# One past the highest address a read can name. ctypes does not reject a larger (or negative) address: it
# silently wraps it (2**64 + 5 becomes 5), so a garbage pointer plus an offset would read somewhere else.
_ADDRESS_END = 1 << 64

# x86-64 is little-endian; the explicit "<" also drops native alignment padding.
_I32 = struct.Struct("<i")
_U8 = struct.Struct("<B")
_F32 = struct.Struct("<f")
_PTR = struct.Struct("<Q")


class MemoryReadError(Exception):
    """A read of the target's memory failed.

    The page was unmapped or freed, the read was partial, or the address is outside the address space.
    Usually that is routine: the game frees and reallocates objects while we walk pointer chains through
    them. A stale offset fails the same way, though, so callers skip the unit of work (an entity, a tick,
    a frame) and keep a record of it (see utils.worker_log) rather than drop it. Anything else that
    escapes a read is a bug.
    """

    def __init__(self, address: int, size: int) -> None:
        super().__init__(f"could not read {size} byte(s) at {address:#x}")
        self.address = address
        self.size = size


class AttachError(Exception):
    """Could not attach to the target process."""


class ProcessNotFound(AttachError):
    """No process with that name is running."""


class CouldNotOpenProcess(AttachError):
    """The process exists but OpenProcess refused the read-only handle (access denied, or it just exited)."""


def _open_read_only(process_name: str) -> pymem.Pymem:
    """Attach with a read-only handle and WITHOUT SeDebugPrivilege.

    `pymem.Pymem(process_name)` opens the target with `PROCESS_ALL_ACCESS` and enables SeDebugPrivilege.
    Neither is required to only *read* an unprotected process, so we skip pymem's attach and open the
    handle ourselves with `READ_ONLY_ACCESS` and `debug=False`. Every read then goes through a handle
    that can read memory and query process information, and nothing else: no write, allocate, thread
    creation or code injection. The handle rights and the absence of the debug privilege are the
    concrete artifacts an anti-cheat sees (see "What CORAL reads" in the README).
    """
    entry = pymem.process.process_from_name(process_name)
    if entry is None:
        raise ProcessNotFound(f"{process_name} is not running")

    pm = pymem.Pymem()  # no process_name: do not let pymem take a full-access handle / debug privilege
    pm.process_id = entry.th32ProcessID
    pm.process_handle = pymem.process.open(pm.process_id, debug=False, process_access=READ_ONLY_ACCESS)
    if not pm.process_handle:
        raise CouldNotOpenProcess(f"could not open {process_name} (pid {pm.process_id}) for reading")
    return pm  # no check_wow64(): nothing reads is_WoW64, and reads are decoded as x64 in ProcessMemory


class ProcessMemory:
    """Typed, read-only view of another process's memory, and the lifecycle of the handle behind it.

    Read contract: every read returns the decoded value or raises MemoryReadError. There are no
    sentinel values. A null pointer is data (read_ptr returns 0 because the pointer *is* 0); a failed
    read is not, so it cannot be mistaken for a real 0 (0 is LIFE_ALIVE and a valid team, and 0.0
    sensitivity is a divisor). Callers catch MemoryReadError per unit of work, as
    EntityManager.get_entities does per entity.

    Reads use only the backend's `read_bytes(address=, length=)` and decode here, so tests can stand in
    any object with that method (see tests/fakes.py). Errors the backend raises for anything other than
    a failed read (a closed handle, a bad argument) propagate unchanged: those are bugs, not torn-down
    objects. The lifecycle methods (module_base, is_alive, close) work on the backend's process handle.
    """

    __slots__ = ("_pm",)

    def __init__(self, backend: pymem.Pymem) -> None:
        self._pm = backend

    @classmethod
    def attach(cls, process_name: str) -> "ProcessMemory":
        """Open `process_name` read-only. Raises ProcessNotFound or CouldNotOpenProcess."""
        return cls(_open_read_only(process_name))

    def module_base(self, module_name: str) -> int:
        """Load address of `module_name` in the target. Raises LookupError if it is not loaded (yet)."""
        module = pymem.process.module_from_name(self._pm.process_handle, module_name)
        if module is None:
            raise LookupError(f"{module_name} is not loaded in the target process")
        return module.lpBaseOfDll

    def is_alive(self) -> bool:
        """True while the target runs. Our open handle keeps its pid from being reused after it exits."""
        handle = self._pm.process_handle
        return bool(handle) and win32process.GetExitCodeProcess(handle) == STILL_ACTIVE

    def close(self) -> None:
        """Release the handle. Safe to call twice; any read after this raises pymem's ProcessError."""
        if self._pm.process_handle:
            self._pm.close_process()

    def _read(self, address: int, size: int) -> bytes:
        if address < 0 or address + max(size, 1) > _ADDRESS_END:
            raise MemoryReadError(address, size)
        try:
            data = self._pm.read_bytes(address=address, length=size)
        except pymem.exception.MemoryReadError as e:
            raise MemoryReadError(address, size) from e
        if len(data) != size:
            raise MemoryReadError(address, size)
        return data

    def read_i32(self, address: int) -> int:
        return _I32.unpack(self._read(address, _I32.size))[0]

    def read_u8(self, address: int) -> int:
        """Read a single unsigned byte.

        Source 2 declares m_iTeamNum / m_lifeState as uint8 and packs the next
        field immediately after them, so read_i32 on those offsets silently
        drags in up to three neighbouring bytes.
        """
        return _U8.unpack(self._read(address, _U8.size))[0]

    def read_f32(self, address: int) -> float:
        return _F32.unpack(self._read(address, _F32.size))[0]

    def read_ptr(self, address: int) -> int:
        """Read a 64-bit pointer (unsigned). Returns 0 only when the pointer itself is null."""
        return _PTR.unpack(self._read(address, _PTR.size))[0]

    def read_struct(self, address: int, struct_type: type[T]) -> T:
        return struct_type.from_buffer_copy(self._read(address, sizeof(struct_type)))

    def read_bytes(self, address: int, size: int) -> bytes:
        return self._read(address, size)
