from win32gui import GetForegroundWindow, GetWindowText

CS2_WINDOW_TITLE = "Counter-Strike 2"


def game_focused() -> bool:
    """True while the game window is in the foreground (a title check: no hook, no handle to the game)."""
    return GetWindowText(GetForegroundWindow()) == CS2_WINDOW_TITLE
