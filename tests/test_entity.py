"""Entity list resolution and the per-entity failure boundary, against a fake address space."""

import unittest

from tests.fakes import FakeTarget, make_offsets
from utils.entity import (
    BONE_ARRAY_PTR_OFFSET,
    BONE_STRIDE,
    ENTITIES_PER_CHUNK,
    ENTITY_CHUNKS_OFFSET,
    ENTITY_IDENTITY_STRIDE,
    HANDLE_INDEX_MASK,
    INVALID_HANDLE,
    EntityList,
    EntityManager,
)
from utils.memory import MemoryReadError, ProcessMemory
from utils.structs import EntitySnapshot

CLIENT = 0x7FF6_0000_0000
LIST = 0x1000_0000
CHUNK_BASE = 0x2000_0000
CONTROLLER_BASE = 0x3000_0000
PAWN_BASE = 0x4000_0000
SCENE_BASE = 0x5000_0000
BONES_BASE = 0x6000_0000

OFFSETS = make_offsets(
    dwEntityList=0x100,
    dwLocalPlayerPawn=0x108,
    m_hPlayerPawn=0x10,
    m_iszPlayerName=0x20,
    m_iTeamNum=0x08,
    m_lifeState=0x09,
    m_iHealth=0x0C,
    m_pGameSceneNode=0x18,
    m_modelState=0x40,
)
BONE_INDICES = {"neck": 1, "head": 2}
LOCAL_TEAM, ENEMY_TEAM = 2, 3


class FakeWorld:
    """Builds an entity list in a FakeTarget with the layout utils.entity expects."""

    def __init__(self) -> None:
        self.target = FakeTarget()
        self.mem = ProcessMemory(self.target)
        self.target.map(CLIENT, 0x200)
        self.target.map(LIST, ENTITY_CHUNKS_OFFSET + 8 * 64)
        self.target.poke(CLIENT + OFFSETS.dwEntityList, "Q", LIST)

    def chunk(self, chunk_no: int) -> int:
        address = CHUNK_BASE + chunk_no * 0x10_0000
        if not self.target.is_mapped(address):
            self.target.map(address, ENTITIES_PER_CHUNK * ENTITY_IDENTITY_STRIDE)
            self.target.poke(LIST + ENTITY_CHUNKS_OFFSET + 8 * chunk_no, "Q", address)
        return address

    def place(self, index: int, instance: int) -> None:
        chunk_no, slot = divmod(index, ENTITIES_PER_CHUNK)
        self.target.poke(self.chunk(chunk_no) + ENTITY_IDENTITY_STRIDE * slot, "Q", instance)

    def pawn(self, index: int, team: int, *, alive: bool = True, health: int = 100, bones: bool = True) -> int:
        pawn = self.target.map(PAWN_BASE + index * 0x1000, 0x100)
        self.target.poke(pawn + OFFSETS.m_iTeamNum, "B", team)
        self.target.poke(pawn + OFFSETS.m_lifeState, "B", 0 if alive else 1)
        self.target.poke(pawn + OFFSETS.m_iHealth, "i", health)
        if bones:
            scene = self.target.map(SCENE_BASE + index * 0x1000, 0x100)
            bone_array = self.target.map(BONES_BASE + index * 0x1000, 0x400)
            self.target.poke(pawn + OFFSETS.m_pGameSceneNode, "Q", scene)
            self.target.poke(scene + OFFSETS.m_modelState + BONE_ARRAY_PTR_OFFSET, "Q", bone_array)
            for bone in BONE_INDICES.values():
                self.target.poke(bone_array + bone * BONE_STRIDE, "fff", float(index), float(bone), 64.0)
        self.place(index, pawn)
        return pawn

    def controller(self, index: int, pawn_handle: int, name: bytes) -> int:
        controller = self.target.map(CONTROLLER_BASE + index * 0x1000, 0x100)
        self.target.poke(controller + OFFSETS.m_hPlayerPawn, "i", pawn_handle)
        self.target.poke(controller + OFFSETS.m_iszPlayerName, f"{len(name)}s", name)
        self.place(index, controller)
        return controller

    def local_player(self, pawn_index: int) -> int:
        pawn = self.pawn(pawn_index, LOCAL_TEAM)
        self.target.poke(CLIENT + OFFSETS.dwLocalPlayerPawn, "Q", pawn)
        self.controller(1, pawn_index, b"me")
        return pawn

    def manager(self) -> EntityManager:
        return EntityManager(self.mem, CLIENT, OFFSETS, BONE_INDICES)


def handle(index: int, serial: int = 7) -> int:
    return (serial << 15) | index


class EntityManagerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = FakeWorld()
        self.world.local_player(pawn_index=300)
        self.dropped: list[MemoryReadError] = []

    def frame(self) -> list[EntitySnapshot]:
        return self.world.manager().get_entities(on_dropped=self.dropped.append)

    def test_returns_alive_enemies_only(self) -> None:
        w = self.world
        enemy = w.pawn(600, ENEMY_TEAM, health=73)  # pawn in chunk 1, reached through a handle with serial bits
        w.controller(2, handle(600), b"enemy")
        w.pawn(301, LOCAL_TEAM)
        w.controller(3, handle(301), b"teammate")
        w.pawn(302, ENEMY_TEAM, alive=False)
        w.controller(4, handle(302), b"dead")
        w.controller(5, INVALID_HANDLE, b"spectator")

        snapshots = self.frame()

        self.assertEqual([s.name for s in snapshots], ["enemy"])
        s = snapshots[0]
        self.assertEqual((s.address, s.team, s.health), (enemy, ENEMY_TEAM, 73))
        self.assertEqual(s.bones, {"neck": (600.0, 1.0, 64.0), "head": (600.0, 2.0, 64.0)})
        self.assertEqual(self.dropped, [])

    def test_torn_down_enemy_is_dropped_and_the_rest_of_the_frame_kept(self) -> None:
        w = self.world
        gone = w.pawn(400, ENEMY_TEAM)
        w.controller(2, handle(400), b"gone")
        w.pawn(401, ENEMY_TEAM)
        w.controller(3, handle(401), b"still here")
        w.target.unmap(gone)  # freed by the game between the handle lookup and the field reads

        self.assertEqual([s.name for s in self.frame()], ["still here"])
        (failure,) = self.dropped  # handed to the caller to log, not swallowed
        self.assertEqual(failure.address, gone + OFFSETS.m_lifeState)

    def test_unreadable_bones_drop_only_that_entity(self) -> None:
        w = self.world
        w.pawn(400, ENEMY_TEAM)
        w.controller(2, handle(400), b"no bones")
        w.pawn(401, ENEMY_TEAM)
        w.controller(3, handle(401), b"bones")
        w.target.unmap(BONES_BASE + 400 * 0x1000)

        self.assertEqual([s.name for s in self.frame()], ["bones"])
        self.assertEqual(len(self.dropped), 1)

    def test_null_scene_node_gives_an_entity_without_bones(self) -> None:
        w = self.world
        w.pawn(400, ENEMY_TEAM, bones=False)
        w.controller(2, handle(400), b"no scene")

        (snapshot,) = self.frame()
        self.assertEqual(snapshot.bones, {})

    def test_no_local_pawn_means_no_entities(self) -> None:
        w = self.world
        w.pawn(400, ENEMY_TEAM)
        w.controller(2, handle(400), b"enemy")
        w.target.poke(CLIENT + OFFSETS.dwLocalPlayerPawn, "Q", 0)

        self.assertEqual(self.frame(), [])

    def test_unreadable_client_globals_fail_the_frame_for_the_caller_to_log(self) -> None:
        self.world.target.unmap(CLIENT)
        with self.assertRaises(MemoryReadError):
            self.frame()

    def test_unreadable_chunk_array_ends_the_frame_after_one_read(self) -> None:
        w = self.world
        w.pawn(400, ENEMY_TEAM)
        w.controller(2, handle(400), b"enemy")
        header_only = w.target.map(0x1100_0000, ENTITY_CHUNKS_OFFSET)
        w.target.poke(CLIENT + OFFSETS.dwEntityList, "Q", header_only)

        with self.assertRaises(MemoryReadError):
            self.frame()
        self.assertEqual(w.target.reads[header_only + ENTITY_CHUNKS_OFFSET], 1)

    def test_chunk_pointers_are_read_once_per_frame(self) -> None:
        w = self.world
        for i in range(2, 10):
            w.pawn(400 + i, ENEMY_TEAM)
            w.controller(i, handle(400 + i), b"enemy")

        self.assertEqual(len(self.frame()), 8)
        self.assertEqual(w.target.reads[LIST + ENTITY_CHUNKS_OFFSET], 1)


class EntityListTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = FakeWorld()
        self.entities = EntityList(self.world.mem, LIST)

    def test_index_resolves_through_its_chunk(self) -> None:
        pawn = self.world.pawn(ENTITIES_PER_CHUNK + 88, ENEMY_TEAM)
        self.assertEqual(self.entities.entity(ENTITIES_PER_CHUNK + 88), pawn)

    def test_handle_serial_bits_are_ignored(self) -> None:
        pawn = self.world.pawn(600, ENEMY_TEAM)
        self.assertEqual(self.entities.from_handle(handle(600, serial=5)), pawn)
        # a handle whose top bit is set comes back negative from read_i32; its index bits are unchanged
        self.assertEqual(self.entities.from_handle(handle(600, serial=0x1FFFF) - (1 << 32)), pawn)

    def test_null_and_invalid_handles_resolve_to_nothing(self) -> None:
        # occupy the slots the raw bits would point at, so 0 cannot come from an empty slot
        self.world.pawn(0, ENEMY_TEAM)
        self.world.pawn(INVALID_HANDLE & HANDLE_INDEX_MASK, ENEMY_TEAM)
        self.assertEqual(self.entities.from_handle(0), 0)
        self.assertEqual(self.entities.from_handle(INVALID_HANDLE), 0)

    def test_at_reads_the_list_from_client_globals(self) -> None:
        pawn = self.world.pawn(5, ENEMY_TEAM)
        self.assertEqual(EntityList.at(self.world.mem, CLIENT, OFFSETS).entity(5), pawn)

    def test_at_returns_none_when_there_is_no_list(self) -> None:
        self.world.target.poke(CLIENT + OFFSETS.dwEntityList, "Q", 0)
        self.assertIsNone(EntityList.at(self.world.mem, CLIENT, OFFSETS))

    def test_at_fails_once_when_the_chunk_array_is_unreadable(self) -> None:
        header_only = self.world.target.map(0x1100_0000, ENTITY_CHUNKS_OFFSET)
        self.world.target.poke(CLIENT + OFFSETS.dwEntityList, "Q", header_only)
        with self.assertRaises(MemoryReadError):
            EntityList.at(self.world.mem, CLIENT, OFFSETS)

    def test_out_of_range_index_resolves_to_nothing_without_reading(self) -> None:
        for index in (-1, 0x8000):
            with self.subTest(index):
                self.assertEqual(self.entities.entity(index), 0)
        self.assertEqual(sum(self.world.target.reads.values()), 0)

    def test_missing_chunk_resolves_to_nothing(self) -> None:
        self.assertEqual(self.entities.entity(3 * ENTITIES_PER_CHUNK + 1), 0)


if __name__ == "__main__":
    unittest.main()
