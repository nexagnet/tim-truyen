"""Sino-Vietnamese (Hán Việt) readings of Chinese titles, from the Unicode Unihan database.

The file Unihan_Readings.txt (column kVietnamese) is public Unicode data and is not bundled: download
Unihan.zip from unicode.org and pass the path (scripts/vietnamize.py --unihan). Without it nothing here
runs and titles are written by the model alone.
"""
import re
from pathlib import Path

_CJK = re.compile(r"[一-鿿㐀-䶿]")


class Readings:
    def __init__(self, table: dict[str, str] | None = None):
        self.table = table or {}

    @classmethod
    def from_unihan(cls, readings: Path) -> "Readings":
        table = {}
        for line in Path(readings).read_text(encoding="utf-8").splitlines():
            if not line.startswith("U+"):
                continue
            code, field, value = (line.split("\t") + ["", ""])[:3]
            if field == "kVietnamese" and value.strip():
                table.setdefault(chr(int(code[2:], 16)), value.split()[0])  # first reading is the common one
        return cls(table)

    def read(self, text: str) -> str | None:
        """Title-cased Hán Việt reading, or None when any character is unknown (a gap is not guessed)."""
        syllables = []
        for char in text or "":
            if _CJK.match(char):
                reading = self.table.get(char)
                if reading is None:
                    return None
                syllables.append(reading.capitalize())
            elif char.isspace() or char in "·・":
                continue
        return " ".join(syllables) or None
