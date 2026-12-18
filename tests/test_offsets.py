"""Loading the cs2-dumper output into Offsets, from a temporary directory (the real output/ is not read)."""

import json
import tempfile
import unittest
from dataclasses import fields
from pathlib import Path

from utils.offsets import CLIENT_MODULE, OffsetError, Offsets, load_offsets


def _dump(globals_: dict[str, int], schema: dict[str, dict[str, int]]) -> tuple[dict, dict]:
    offsets_json = {CLIENT_MODULE: globals_}
    client_json = {CLIENT_MODULE: {"classes": {cls: {"fields": fs} for cls, fs in schema.items()}}}
    return offsets_json, client_json


def _complete_dump() -> tuple[dict, dict]:
    """A dump with every offset Offsets declares, each set to a distinct value."""
    globals_: dict[str, int] = {}
    schema: dict[str, dict[str, int]] = {}
    for i, f in enumerate(fields(Offsets), start=1):
        schema_class = f.metadata["schema_class"]
        if schema_class is None:
            globals_[f.name] = 0x1000 * i
        else:
            schema.setdefault(schema_class, {})[f.name] = 0x10 * i
    return _dump(globals_, schema)


class LoadOffsetsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, offsets_json: dict | None, client_json: dict | None) -> None:
        if offsets_json is not None:
            (self.dir / "offsets.json").write_text(json.dumps(offsets_json), encoding="utf-8")
        if client_json is not None:
            (self.dir / "client_dll.json").write_text(json.dumps(client_json), encoding="utf-8")

    def test_complete_dump_loads_every_offset(self) -> None:
        offsets_json, client_json = _complete_dump()
        self.write(offsets_json, client_json)
        offsets = load_offsets(self.dir)
        self.assertEqual(offsets.dwEntityList, offsets_json[CLIENT_MODULE]["dwEntityList"])
        self.assertEqual(
            offsets.m_iHealth, client_json[CLIENT_MODULE]["classes"]["C_BaseEntity"]["fields"]["m_iHealth"]
        )

    def test_offsets_are_immutable(self) -> None:
        self.write(*_complete_dump())
        offsets = load_offsets(self.dir)
        with self.assertRaises(AttributeError):
            offsets.dwEntityList = 0  # type: ignore[misc]

    def test_missing_file_says_to_dump(self) -> None:
        offsets_json, _ = _complete_dump()
        self.write(offsets_json, None)
        with self.assertRaisesRegex(OffsetError, "client_dll.json.*start.bat"):
            load_offsets(self.dir)

    def test_missing_field_is_named_with_its_class(self) -> None:
        offsets_json, client_json = _complete_dump()
        del client_json[CLIENT_MODULE]["classes"]["C_CSPlayerPawn"]["fields"]["m_iShotsFired"]
        self.write(offsets_json, client_json)
        with self.assertRaisesRegex(OffsetError, "m_iShotsFired.*C_CSPlayerPawn"):
            load_offsets(self.dir)

    def test_missing_global_is_named(self) -> None:
        offsets_json, client_json = _complete_dump()
        del offsets_json[CLIENT_MODULE]["dwViewMatrix"]
        self.write(offsets_json, client_json)
        with self.assertRaisesRegex(OffsetError, "dwViewMatrix.*offsets.json"):
            load_offsets(self.dir)

    def test_malformed_json_is_an_offset_error(self) -> None:
        (self.dir / "offsets.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(OffsetError):
            load_offsets(self.dir)


if __name__ == "__main__":
    unittest.main()
