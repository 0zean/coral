import struct
from collections.abc import Callable

from utils.memory import MemoryReadError, ProcessMemory
from utils.offsets import Offsets
from utils.player import local_pawn, read_team
from utils.structs import EntitySnapshot

LIFE_ALIVE = 0
MAX_PLAYERS = 64
INVALID_HANDLE = -1  # CHandle 0xFFFFFFFF read as signed i32
BONE_STRIDE = 0x20  # bytes per bone entry; only the leading xyz floats are read
BONE_ARRAY_PTR_OFFSET = 0x80  # m_modelState -> bone array pointer (not in client_dll.json; recheck after game updates)
_BONE_XYZ = struct.Struct("<fff")

# Entity list layout (CGameEntitySystem). Not in the offset dump; recheck after game updates.
ENTITY_CHUNKS_OFFSET = 0x10  # entity list -> array of chunk pointers, 8 bytes each
ENTITIES_PER_CHUNK = 512  # entity index // 512 picks the chunk, index % 512 the slot
ENTITY_IDENTITY_STRIDE = 0x70  # sizeof(CEntityIdentity): last field m_pNextByClass at 0x68, 8 bytes
HANDLE_INDEX_MASK = 0x7FFF  # a CHandle's low 15 bits are the entity index; the bits above are a serial


class EntityList:
    """The game's entity list, resolving entity indices and handles to instance addresses.

    The list (found at client.dll + dwEntityList) holds pointers to chunks of 512 CEntityIdentity slots;
    the first field of each slot is the entity's instance pointer. This class is the one place that
    layout is encoded.

    Chunk pointers are cached for the life of the object, so take a fresh one per frame or tick with
    EntityList.at rather than keeping it around.
    """

    __slots__ = ("_base", "_chunks", "_mem")

    def __init__(self, mem: ProcessMemory, base: int) -> None:
        self._mem = mem
        self._base = base
        self._chunks: dict[int, int] = {}

    @classmethod
    def at(cls, mem: ProcessMemory, client: int, offsets: Offsets) -> "EntityList | None":
        """The entity list as of now, or None when there is none (main menu).

        Chunk 0 (indices 0..511: the world and every player controller) is read up front, so a list whose
        chunk array is unreadable fails here, once, rather than on every lookup. Raises MemoryReadError.
        """
        base = mem.read_ptr(client + offsets.dwEntityList)
        if not base:
            return None
        entities = cls(mem, base)
        entities._chunk(0)
        return entities

    def _chunk(self, chunk_no: int) -> int:
        chunk = self._chunks.get(chunk_no)
        if chunk is None:
            chunk = self._mem.read_ptr(self._base + ENTITY_CHUNKS_OFFSET + 8 * chunk_no)
            self._chunks[chunk_no] = chunk
        return chunk

    def entity(self, index: int) -> int:
        """Instance address of the entity at `index`, or 0 if there is none.

        Raises MemoryReadError if the list or the slot cannot be read.
        """
        if not 0 <= index <= HANDLE_INDEX_MASK:
            return 0
        chunk_no, slot = divmod(index, ENTITIES_PER_CHUNK)
        chunk = self._chunk(chunk_no)
        if not chunk:
            return 0
        return self._mem.read_ptr(chunk + ENTITY_IDENTITY_STRIDE * slot)

    def from_handle(self, handle: int) -> int:
        """Instance address a CHandle (read as i32) refers to, or 0 for a null or invalid handle."""
        if handle in (0, INVALID_HANDLE):
            return 0
        return self.entity(handle & HANDLE_INDEX_MASK)


class EntityManager:
    """Reads all visible entities at once"""

    __slots__ = ("_mem", "_client", "_offsets", "_bone_indices")

    def __init__(self, mem: ProcessMemory, client: int, offsets: Offsets, bone_indices: dict[str, int]) -> None:
        self._mem = mem
        self._client = client
        self._offsets = offsets
        self._bone_indices = bone_indices

    def _local_team(self) -> tuple[int, int]:
        pawn = local_pawn(self._mem, self._client, self._offsets)
        if not pawn:
            return 0, -1
        return pawn, read_team(self._mem, pawn, self._offsets)

    def _batch_bones(self, bone_matrix: int) -> dict[str, tuple[float, float, float]]:
        indices = self._bone_indices
        if not indices:
            return {}

        min_idx = min(indices.values())
        max_idx = max(indices.values())
        base_offset = min_idx * BONE_STRIDE
        total_bytes = (max_idx - min_idx + 1) * BONE_STRIDE

        region = self._mem.read_bytes(bone_matrix + base_offset, total_bytes)  # one read for every bone

        bones: dict[str, tuple[float, float, float]] = {}
        for name, idx in indices.items():
            bones[name] = _BONE_XYZ.unpack_from(region, (idx - min_idx) * BONE_STRIDE)
        return bones

    def get_entities(self, on_dropped: Callable[[MemoryReadError], None]) -> list[EntitySnapshot]:
        """Snapshots of every living enemy player this frame.

        Raises MemoryReadError if the frame cannot start (entity list or local player unreadable). A player
        whose reads fail mid-walk is skipped and the failure passed to `on_dropped`: usually the player was
        freed mid-read, but a stale schema offset fails the same way, for every player, so the caller logs it.
        """
        mem = self._mem
        off = self._offsets
        snapshots: list[EntitySnapshot] = []

        entities = EntityList.at(mem, self._client, off)
        local_addr, local_team = self._local_team()
        if entities is None or not local_addr:
            # main menu / between rounds: no entity list, or no local pawn to filter teams against
            return snapshots

        for i in range(1, MAX_PLAYERS + 1):  # index 0 is the world entity; player controllers are 1..64
            try:
                controller = entities.entity(i)
                if not controller:
                    continue

                pawn = entities.from_handle(mem.read_i32(controller + off.m_hPlayerPawn))
                if not pawn or pawn == local_addr:
                    continue

                if mem.read_u8(pawn + off.m_lifeState) != LIFE_ALIVE:
                    continue

                team = read_team(mem, pawn, off)
                if team == local_team:
                    continue

                raw_name = mem.read_bytes(controller + off.m_iszPlayerName, 64)
                name = raw_name.split(b"\x00")[0].decode("utf-8", "ignore")
                health = mem.read_i32(pawn + off.m_iHealth)

                scene = mem.read_ptr(pawn + off.m_pGameSceneNode)
                bone_matrix = mem.read_ptr(scene + off.m_modelState + BONE_ARRAY_PTR_OFFSET) if scene else 0
                bones = self._batch_bones(bone_matrix) if bone_matrix else {}
            except MemoryReadError as exc:
                on_dropped(exc)  # torn down mid-walk, or a stale offset: drop this slot, keep the frame
                continue

            snapshots.append(EntitySnapshot(address=pawn, team=team, health=health, name=name, bones=bones))

        return snapshots
