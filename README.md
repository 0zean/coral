<h1 align="center">
    <img src="/assets/banner.png" width="450"/>
</h1>

<p align="center">
    <a href="https://raw.githubusercontent.com/0zean/coral/main/LICENSE" target="_blank">MIT License</a>
</p>

<div align="center">
    <img src="https://img.shields.io/github/stars/0zean/oasis?style=for-the-badge&logo=github&color=ea7070"/>
    <img src="https://img.shields.io/github/issues/0zean/oasis?style=for-the-badge&logo=github&color=2694ab"/>
    <img src="https://img.shields.io/github/commit-activity/t/0zean/oasis?style=for-the-badge&logo=github&color=e59572"/>
    <img src="https://img.shields.io/github/forks/0zean/oasis?style=for-the-badge&logo=github&color=4dbedf"/>
</div>

A streamlit web-app framework for Counter-Strike 2 mods built using Python. **For Educational purposes only.**

CORAL's memory access is read-only. It opens `cs2.exe` with `PROCESS_VM_READ | PROCESS_QUERY_INFORMATION` and without SeDebugPrivilege, and it never writes to or injects into the game. The features built on those reads are not passive, though. The trigger bot and RCS act on what they read by synthesizing mouse input (`SendInput`), and ESP draws a topmost overlay window over the game.

<div align="center">
<img src="/assets/demo.png" alt="icon"/>
</div>

# Setup

You'll need [a2x's cs2-dumper](https://github.com/a2x/cs2-dumper) for updating offsets at launch. You can find the `cs2-dumper.exe` under releases or, preferably, compile it yourself so its up to date.

Once downloaded, place it in the same folder as this repo after cloning.

## 🎚️ Features:

- [x] RCS (amount slider)
- [x] Trigger Bot (trigger key)
- [x] ESP (box, health, name, skeleton)
- [ ] Misc

### 🧬 1. Clone the Repo

```bash
git clone https://github.com/0zean/coral.git
```

### 🛠️ + 📦 2. Create virtual env & install libraries

Simultaneously create venv and install dependencies via `uv` (make sure [uv](https://docs.astral.sh/uv/getting-started/installation/) is installed first):

```bash
uv sync
```

### 🚀 3. Run the application

To start the streamlit app, have CS2 running and double-click `start.bat`. This will run the offset dumper and start the streamlit server.

The web app will compile and then start running at `http://localhost:8501` which will be automatically copied to the clipboard.

The control panel has no authentication, so `.streamlit/config.toml` binds it to `localhost` only. Keep it that way: anyone who can reach port `8501` can switch the features on and off.

### 🧪 Tests

The memory layer, the entity walk, the pawn reads, offset loading and the worker failure log are tested against a fake, in-process address space (`tests/fakes.py`) and throwaway dump files. The tests never open or read a real process.

```bash
uv run python -m unittest
```

### ⚠️ Warning

Cheating in Counter-Strike 2 is not condoned and there is no guarentee this app won't result in a ban. This project is intended for educational purposes: it shows what read-only memory access to a game can recover, and what features built on those reads do to the game (synthesized input, an overlay), so the vectors are visible to people building anti-cheats. **Use at your own risk!**
