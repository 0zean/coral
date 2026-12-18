import json
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

CLIENT_MODULE = "client.dll"  # the module the dump describes: globals are relative to its load address
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"


class OffsetError(RuntimeError):
    """The offset dump is missing, unreadable, or lacks an offset CORAL needs."""


def _global() -> Any:
    """An offset from offsets.json, relative to client.dll's load address."""
    return field(metadata={"schema_class": None})


def _schema(class_name: str) -> Any:
    """A field offset from client_dll.json, relative to an instance of `class_name`."""
    return field(metadata={"schema_class": class_name})


@dataclass(frozen=True, slots=True)
class Offsets:
    """Every offset CORAL reads, named as cs2-dumper names them. Declare a new one here, with its source."""

    dwEntityList: int = _global()
    dwLocalPlayerPawn: int = _global()
    dwSensitivity: int = _global()
    dwSensitivity_sensitivity: int = _global()
    dwViewMatrix: int = _global()
    m_hPlayerPawn: int = _schema("CCSPlayerController")
    m_iszPlayerName: int = _schema("CBasePlayerController")
    m_iTeamNum: int = _schema("C_BaseEntity")
    m_iHealth: int = _schema("C_BaseEntity")
    m_lifeState: int = _schema("C_BaseEntity")
    m_pGameSceneNode: int = _schema("C_BaseEntity")
    m_iIDEntIndex: int = _schema("C_CSPlayerPawn")
    m_iShotsFired: int = _schema("C_CSPlayerPawn")
    m_pAimPunchServices: int = _schema("C_CSPlayerPawn")
    m_modelState: int = _schema("CSkeletonInstance")


def _load_json(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError as e:
        raise OffsetError(f"Offset file not found: {path} (run start.bat to dump offsets)") from e
    except (OSError, ValueError) as e:
        raise OffsetError(f"Failed to load {path}: {e}") from e


def load_offsets(output_dir: Path = OUTPUT_DIR) -> Offsets:
    """Read the cs2-dumper output in `output_dir`. Raises OffsetError naming whatever is missing."""
    globals_json = _load_json(output_dir / "offsets.json")
    schema_json = _load_json(output_dir / "client_dll.json")

    values: dict[str, int] = {}
    for f in fields(Offsets):
        schema_class = f.metadata["schema_class"]
        try:
            if schema_class is None:
                values[f.name] = globals_json[CLIENT_MODULE][f.name]
            else:
                values[f.name] = schema_json[CLIENT_MODULE]["classes"][schema_class]["fields"][f.name]
        except (KeyError, TypeError) as e:
            where = "offsets.json" if schema_class is None else f"class '{schema_class}' in client_dll.json"
            raise OffsetError(f"Offset '{f.name}' not found in {where} (re-run start.bat after a game update)") from e
    return Offsets(**values)
