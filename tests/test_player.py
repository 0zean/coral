"""Pawn field reads used by the workers, against a fake address space."""

import unittest
from ctypes import sizeof

from tests.fakes import FakeTarget, make_offsets
from utils.memory import MemoryReadError, ProcessMemory
from utils.player import AIM_PUNCH_VECTOR_OFFSET, local_pawn, read_rcs_state, read_team
from utils.structs import Vec3

CLIENT = 0x7FF6_0000_0000
PAWN = 0x4000_0000
SERVICES = 0x4100_0000
PUNCH_HISTORY = 0x4200_0000
SENSITIVITY = 0x4300_0000

OFFSETS = make_offsets(
    dwLocalPlayerPawn=0x10,
    dwSensitivity=0x18,
    dwSensitivity_sensitivity=0x40,
    m_iTeamNum=0x08,
    m_iShotsFired=0x20,
    m_pAimPunchServices=0x28,
)


class PlayerReadsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.target = FakeTarget()
        self.mem = ProcessMemory(self.target)
        self.target.map(CLIENT, 0x100)
        self.target.map(PAWN, 0x100)
        self.target.map(SERVICES, 0x100)
        self.target.map(PUNCH_HISTORY, 0x100)
        self.target.map(SENSITIVITY, 0x100)
        self.target.poke(CLIENT + OFFSETS.dwLocalPlayerPawn, "Q", PAWN)
        self.target.poke(CLIENT + OFFSETS.dwSensitivity, "Q", SENSITIVITY)
        self.target.poke(SENSITIVITY + OFFSETS.dwSensitivity_sensitivity, "f", 2.5)
        self.target.poke(PAWN + OFFSETS.m_iShotsFired, "i", 4)
        self.target.poke(PAWN + OFFSETS.m_pAimPunchServices, "Q", SERVICES)

    def set_punch_history(self, count: int, data: int = PUNCH_HISTORY) -> None:
        self.target.poke(SERVICES + AIM_PUNCH_VECTOR_OFFSET, "QQ", count, data)

    def punch(self) -> tuple[float, float, float]:
        return read_rcs_state(self.mem, PAWN, CLIENT, OFFSETS)[1]

    def test_local_pawn_and_team(self) -> None:
        self.target.poke(PAWN + OFFSETS.m_iTeamNum, "BBBB", 3, 0xAA, 0xBB, 0xCC)  # uint8 packed with neighbours
        self.assertEqual(local_pawn(self.mem, CLIENT, OFFSETS), PAWN)
        self.assertEqual(read_team(self.mem, PAWN, OFFSETS), 3)

    def test_latest_punch_is_the_last_element_of_the_history(self) -> None:
        for i in range(3):
            self.target.poke(PUNCH_HISTORY + i * sizeof(Vec3), "fff", float(i), -float(i), 0.0)
        self.set_punch_history(3)
        self.assertEqual(self.punch(), (2.0, -2.0, 0.0))

    def test_shots_and_sensitivity(self) -> None:
        self.set_punch_history(0)
        shots, _, sensitivity = read_rcs_state(self.mem, PAWN, CLIENT, OFFSETS)
        self.assertEqual((shots, sensitivity), (4, 2.5))

    def test_missing_sensitivity_object_defaults_to_one(self) -> None:
        self.set_punch_history(0)
        self.target.poke(CLIENT + OFFSETS.dwSensitivity, "Q", 0)
        self.assertEqual(read_rcs_state(self.mem, PAWN, CLIENT, OFFSETS)[2], 1.0)

    def test_no_punch_data_is_zero_punch(self) -> None:
        cases = {
            "empty history": (0, PUNCH_HISTORY),
            "implausible count": (0xFFFF, PUNCH_HISTORY),
            "null data": (3, 0),
        }
        for name, (count, data) in cases.items():
            with self.subTest(name):
                self.set_punch_history(count, data)
                self.assertEqual(self.punch(), (0.0, 0.0, 0.0))

    def test_no_punch_services_is_zero_punch(self) -> None:
        self.target.poke(PAWN + OFFSETS.m_pAimPunchServices, "Q", 0)
        self.assertEqual(self.punch(), (0.0, 0.0, 0.0))

    def test_unreadable_punch_history_is_a_read_failure_not_zero_punch(self) -> None:
        self.set_punch_history(3, 0x7000_0000)  # plausible but unmapped: the vector was freed
        with self.assertRaises(MemoryReadError):
            self.punch()


if __name__ == "__main__":
    unittest.main()
