from ctypes import sizeof

from utils.memory import ProcessMemory
from utils.offsets import Offsets
from utils.structs import C_UTL_VECTOR, Vec3

AIM_PUNCH_VECTOR_OFFSET = 0x88  # m_pAimPunchServices -> CUtlVector<QAngle> (not in client_dll.json)


def local_pawn(mem: ProcessMemory, client: int, offsets: Offsets) -> int:
    """Address of the local player's pawn, or 0 when there is none (main menu, between rounds)."""
    return mem.read_ptr(client + offsets.dwLocalPlayerPawn)


def read_team(mem: ProcessMemory, pawn: int, offsets: Offsets) -> int:
    """Team number of a pawn. m_iTeamNum is a uint8: see ProcessMemory.read_u8 for why the width matters."""
    return mem.read_u8(pawn + offsets.m_iTeamNum)


def _read_aim_punch(mem: ProcessMemory, player_addr: int, offsets: Offsets) -> tuple[float, float, float]:
    """Latest aim-punch angle, or zeros when there is none (no punch services, empty history).

    Raises MemoryReadError if any read fails: a failed read is not "no punch".
    """
    services_ptr = mem.read_ptr(player_addr + offsets.m_pAimPunchServices)
    if not services_ptr:
        return (0.0, 0.0, 0.0)

    utlvec = mem.read_struct(services_ptr + AIM_PUNCH_VECTOR_OFFSET, C_UTL_VECTOR)
    if not (0 < utlvec.Count < 0xFFFF) or not utlvec.Data:
        return (0.0, 0.0, 0.0)

    v = mem.read_struct(utlvec.Data + (utlvec.Count - 1) * sizeof(Vec3), Vec3)
    return (v.x, v.y, v.z)


def read_rcs_state(
    mem: ProcessMemory, player_addr: int, client: int, offsets: Offsets
) -> tuple[int, tuple[float, float, float], float]:
    """Shots fired, latest aim punch and mouse sensitivity. Raises MemoryReadError if any read fails."""
    shots_fired = mem.read_i32(player_addr + offsets.m_iShotsFired)
    sens_ptr = mem.read_ptr(client + offsets.dwSensitivity)
    sensitivity = mem.read_f32(sens_ptr + offsets.dwSensitivity_sensitivity) if sens_ptr else 1.0
    return shots_fired, _read_aim_punch(mem, player_addr, offsets), sensitivity
