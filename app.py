import os
import threading
from collections.abc import Callable
from pathlib import Path

import streamlit as st

from functions.esp import ESPController
from functions.rcs import rcs
from functions.trig import trig
from utils.config import TRIGGER_KEYS
from utils.memory import CouldNotOpenProcess, ProcessMemory, ProcessNotFound
from utils.offsets import CLIENT_MODULE, OffsetError, Offsets, load_offsets
from utils.thread_manager import ThreadConfig, ThreadManager

GAME_PROCESS = "cs2.exe"

st.set_page_config(
    page_title="CORAL.py",
    page_icon="\U0001f420",
    layout="centered",
    initial_sidebar_state="collapsed",
)
state = st.session_state
_HERE = Path(__file__).resolve().parent

if st.sidebar.button("Shut Down"):
    os._exit(0)  # daemon workers and the raylib window go down with the process

Attachment = tuple[ProcessMemory, int, Offsets, ThreadManager]


def _still_attached(res: Attachment) -> bool:
    mem, _, _, mgr = res
    if mem.is_alive():
        return True
    mgr.stop_all()  # the game exited: stop the old workers before re-attaching
    mem.close()
    return False


@st.cache_resource(validate=_still_attached)  # one attach per server process, shared by every tab and refresh
def _attach() -> Attachment:
    # Offsets are read here, not at import, so a re-attach after a game update picks up a fresh dump.
    offsets = load_offsets()
    mem = ProcessMemory.attach(GAME_PROCESS)
    try:
        client = mem.module_base(CLIENT_MODULE)
    except LookupError:
        mem.close()
        raise
    return mem, client, offsets, ThreadManager()


try:
    mem, client, offsets, thread_mgr = _attach()
except OffsetError as e:
    st.error(str(e), icon="\U0001f6a8")
    st.stop()
except ProcessNotFound:
    st.error(f"{GAME_PROCESS} not found!", icon="\U0001f6a8")
    st.stop()
except CouldNotOpenProcess:
    st.error(f"Could not open {GAME_PROCESS} for reading (try running CORAL as administrator).", icon="\U0001f6a8")
    st.stop()
except LookupError:
    st.error(f"{CLIENT_MODULE} not found in {GAME_PROCESS}!", icon="\U0001f6a8")
    st.stop()


def _esp(stop_event: threading.Event, _cfg: ThreadConfig, mem: ProcessMemory, client: int, offsets: Offsets) -> None:
    ESPController(mem, client, offsets).run(stop_event)


def _toggle_worker(name: str, enabled: bool, worker: Callable[..., None]) -> None:
    """Run `worker` while its toggle is on. Starting and stopping the thread is the only on/off switch."""
    if enabled and not thread_mgr.is_running(name):
        thread_mgr.start_thread(name, worker, (mem, client, offsets))
    elif not enabled and thread_mgr.is_running(name):
        thread_mgr.stop_thread(name)


if "loaded" not in state:
    st.toast("coral.py loaded", icon="\U0001f4af")
    st.balloons()
    state.loaded = True

# App design + layout
with open(_HERE / "assets" / "style.css", encoding="utf-8") as f:
    st.html(f"<style>{f.read()}</style>")

st.html(
    '<h1 class="title-font">'
    'C<span style="color:#fdc4b6;">o</span>'
    '<span style="color:#e59572;">r</span>'
    '<span style="color:#2694ab;">a</span>'
    '<span style="color:#4dbedf;">l</span>🐠'
    "</h1>"
)

tab_aim, tab_esp, tab_misc = st.tabs(["Aim", "ESP", "Misc"])

# Aim Tab
with tab_aim:
    col_toggle, col_control = st.columns(2)

    with col_toggle:
        enable_trigger = st.toggle("Enable trigger bot")
        _toggle_worker("tbot", enable_trigger, trig)

        enable_rcs = st.toggle("Enable RCS")
        _toggle_worker("rcs", enable_rcs, rcs)

    with col_control:
        trigkey = st.selectbox(
            "Trigger key  (*x* / *x2* = mouse side-buttons)",
            TRIGGER_KEYS,
            placeholder="Choose a key",
            disabled=not enable_trigger,
        )
        thread_mgr.config.trigger_key = trigkey

        amt = st.slider(
            "RCS amount",
            min_value=0.0,
            max_value=2.0,
            value=2.0,
            step=0.1,
            disabled=not enable_rcs,
        )
        thread_mgr.config.rcs_amount = amt

# ESP Tab
with tab_esp:
    _toggle_worker("esp", st.toggle("Enable ESP"), _esp)
