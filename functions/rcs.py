import logging
import threading
import time

from utils.config import SLEEP_INACTIVE, SLEEP_TICK
from utils.game_window import game_focused
from utils.memory import MemoryReadError, ProcessMemory
from utils.mouse import RelativeMouse
from utils.offsets import Offsets
from utils.player import local_pawn, read_rcs_state
from utils.thread_manager import ThreadConfig
from utils.worker_log import WorkerLog

logger = logging.getLogger(__name__)

SOURCE_M_YAW = 0.022  # Source default m_yaw / m_pitch: degrees of view rotation per mouse count


def rcs(
    stop_event: threading.Event, thread_cfg: ThreadConfig, mem: ProcessMemory, client: int, offsets: Offsets
) -> None:
    """
    Recoil control system function.

    Args:
        stop_event (threading.Event): Event to signal stopping.
        thread_cfg (ThreadConfig): Shared configuration.
        mem (ProcessMemory): Process memory reader.
        client (int): Client module base address.
        offsets (Offsets): Offsets from the dump loaded at attach.
    """
    old_punch = (0.0, 0.0)
    mouse = RelativeMouse()  # owns the sub-pixel carry for this worker thread
    log = WorkerLog(logger, "RCS")

    while not stop_event.is_set():
        try:
            amt = thread_cfg.rcs_amount

            if not game_focused():
                time.sleep(SLEEP_INACTIVE)
                continue

            player_addr = local_pawn(mem, client, offsets)

            if not player_addr:
                old_punch = (0.0, 0.0)
                time.sleep(SLEEP_INACTIVE)  # menus / between rounds: no need to poll at 200 Hz
                continue

            shots_fired, (punch_x, punch_y, _), sensitivity = read_rcs_state(mem, player_addr, client, offsets)

            if 1 < shots_fired < 999_999:
                delta_x = (punch_x - old_punch[0]) * -1.0
                delta_y = (punch_y - old_punch[1]) * -1.0

                # Relative move sent straight through: no cursor read-back, sub-pixel carry retained.
                mouse.move(
                    (delta_y * amt / sensitivity) / -SOURCE_M_YAW,
                    (delta_x * amt / sensitivity) / SOURCE_M_YAW,
                )
            old_punch = (punch_x, punch_y)
            time.sleep(SLEEP_TICK)

        except MemoryReadError as exc:
            log.read_failed(exc)  # pawn or punch vector freed mid-read: skip this tick, keep old_punch
            time.sleep(SLEEP_TICK)
        except Exception as exc:  # noqa: BLE001 - one bug must not stop the loop; WorkerLog reports it
            log.bug(exc)
            time.sleep(SLEEP_TICK)
