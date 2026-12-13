"""Weighted Custom Solo Oracle, Meaning, Rumor & Sensory Tables (§1.3.5)."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm.rng import DeterministicRngStream

CustomTableKind = Literal[
    "oracle_odds",
    "meaning_action",
    "meaning_theme",
    "rumor",
    "sensory_emote",
]


class WeightedTableEntry(BaseModel):
    """Single weighted row inside a customizable Solo/GM Zero-AI random table."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    weight: int = Field(default=1, ge=1)
    tags: tuple[str, ...] = ()


class CustomTableSpec(BaseModel):
    """Persistent genre/mood weighted table supporting CSV/Markdown/YAML import & export."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    table_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    kind: CustomTableKind = "rumor"
    entries: tuple[WeightedTableEntry, ...] = Field(min_length=1)


class CustomTableRollResult(BaseModel):
    """Deterministic weighted draw outcome from a CustomTableSpec."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    table_id: str
    title: str
    kind: CustomTableKind
    roll_value: int
    total_weight: int
    entry: WeightedTableEntry


class CustomTableRegistry:
    """In-memory & JSON-backed registry of user-customizable weighted tables."""

    def __init__(self, *, storage_path: Path | None = None) -> None:
        self._storage_path = storage_path
        self._tables: dict[str, CustomTableSpec] = {}
        self._seed_defaults()
        if storage_path is not None and storage_path.is_file():
            self._load_file(storage_path)

    def _seed_defaults(self) -> None:
        self._tables["rumors_local"] = CustomTableSpec(
            table_id="rumors_local",
            title="Local Rumors & Leads",
            kind="rumor",
            entries=(
                WeightedTableEntry(
                    entry_id="r1",
                    text="A sealed courier satchel washed ashore near the lower sluice.",
                    weight=3,
                    tags=("lead",),
                ),
                WeightedTableEntry(
                    entry_id="r2",
                    text="Torchlight flickered inside the locked east gallery past midnight.",
                    weight=2,
                    tags=("mystery",),
                ),
                WeightedTableEntry(
                    entry_id="r3",
                    text="Watch patrols doubled along the trade road after a bridge collapse.",
                    weight=2,
                    tags=("threat",),
                ),
            ),
        )
        self._tables["sensory_cues"] = CustomTableSpec(
            table_id="sensory_cues",
            title="Atmospheric Sensory Cues",
            kind="sensory_emote",
            entries=(
                WeightedTableEntry(
                    entry_id="s1",
                    text=(
                        "Cool mist drifts along the flagstones, carrying the scent of ozone "
                        "and pine."
                    ),
                    weight=2,
                ),
                WeightedTableEntry(
                    entry_id="s2",
                    text="Distant metallic chimes echo twice before settling into stillness.",
                    weight=2,
                ),
            ),
        )

    def _load_file(self, path: Path) -> None:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            for item in raw:
                spec = CustomTableSpec.model_validate(item)
                self._tables[spec.table_id] = spec

    def _save_file(self) -> None:
        if self._storage_path is None:
            return
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [self._tables[k].model_dump(mode="json") for k in sorted(self._tables)]
        self._storage_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def list_tables(self) -> tuple[CustomTableSpec, ...]:
        """Return all registered custom weighted tables sorted by table_id."""
        return tuple(self._tables[k] for k in sorted(self._tables))

    def get_table(self, table_id: str) -> CustomTableSpec:
        """Fetch a single table by table_id."""
        spec = self._tables.get(table_id)
        if spec is None:
            raise KeyError(f"Unknown custom table '{table_id}'")
        return spec

    def upsert_table(self, spec: CustomTableSpec) -> CustomTableSpec:
        """Create or update a weighted custom table and persist if configured."""
        self._tables[spec.table_id] = spec
        self._save_file()
        return spec

    def delete_table(self, table_id: str) -> bool:
        """Remove a custom table by table_id if present."""
        removed = self._tables.pop(table_id, None) is not None
        if removed:
            self._save_file()
        return removed

    def roll_table(self, table_id: str, rng: DeterministicRngStream) -> CustomTableRollResult:
        """Select a weighted entry deterministically using DeterministicRngStream."""
        spec = self.get_table(table_id)
        total_weight = sum(entry.weight for entry in spec.entries)
        pick = rng.randint(1, total_weight)
        running = 0
        chosen = spec.entries[-1]
        for entry in spec.entries:
            running += entry.weight
            if pick <= running:
                chosen = entry
                break
        return CustomTableRollResult(
            table_id=spec.table_id,
            title=spec.title,
            kind=spec.kind,
            roll_value=pick,
            total_weight=total_weight,
            entry=chosen,
        )

    def export_table(
        self,
        table_id: str,
        fmt: Literal["csv", "markdown", "yaml"] = "markdown",
    ) -> str:
        """Serialize a custom table losslessly to CSV, Markdown, or YAML."""
        spec = self.get_table(table_id)
        if fmt == "yaml":
            return yaml.safe_dump(spec.model_dump(mode="json"), sort_keys=False)
        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["entry_id", "weight", "tags", "text"])
            for entry in spec.entries:
                writer.writerow([entry.entry_id, entry.weight, "|".join(entry.tags), entry.text])
            return buf.getvalue()
        lines = [
            f"# {spec.title} ({spec.table_id} · {spec.kind})",
            "| Weight | ID | Tags | Entry |",
            "| :---: | :--- | :--- | :--- |",
        ]
        for entry in spec.entries:
            lines.append(
                f"| {entry.weight} | {entry.entry_id} | {','.join(entry.tags)} | {entry.text} |"
            )
        return "\n".join(lines) + "\n"

    def import_table(
        self,
        raw_content: str,
        *,
        fmt: Literal["csv", "markdown", "yaml"] = "yaml",
        table_id: str = "imported_table",
        title: str = "Imported Table",
        kind: CustomTableKind = "rumor",
    ) -> CustomTableSpec:
        """Parse CSV, Markdown table, or YAML into a validated CustomTableSpec & save it."""
        if fmt == "yaml":
            loaded = yaml.safe_load(raw_content)
            if not isinstance(loaded, dict):
                raise ValueError("YAML table import must decode to a mapping.")
            loaded.setdefault("table_id", table_id)
            loaded.setdefault("title", title)
            loaded.setdefault("kind", kind)
            return self.upsert_table(CustomTableSpec.model_validate(loaded))

        entries: list[WeightedTableEntry] = []
        if fmt == "csv":
            reader = csv.DictReader(io.StringIO(raw_content.strip()))
            for idx, row in enumerate(reader, start=1):
                txt = str(row.get("text") or "").strip()
                if not txt:
                    continue
                eid = str(row.get("entry_id") or f"e_{idx}").strip()
                weight = max(1, int(row.get("weight") or 1))
                tags_raw = str(row.get("tags") or "")
                tags = tuple(t.strip() for t in tags_raw.split("|") if t.strip())
                entries.append(WeightedTableEntry(entry_id=eid, text=txt, weight=weight, tags=tags))
        else:
            for line in raw_content.splitlines():
                stripped = line.strip()
                if not stripped.startswith("|") or stripped.startswith("| Weight"):
                    continue
                sep_chars = stripped.replace("|", "").replace(":", "").replace("-", "").strip()
                if not sep_chars:
                    continue
                cols = [c.strip() for c in stripped.strip("|").split("|")]
                if len(cols) >= 4 and cols[0].isdigit():
                    weight = max(1, int(cols[0]))
                    eid = cols[1] or f"e_{len(entries) + 1}"
                    tags = tuple(t.strip() for t in cols[2].split(",") if t.strip())
                    txt = cols[3]
                    if txt:
                        entries.append(
                            WeightedTableEntry(entry_id=eid, text=txt, weight=weight, tags=tags)
                        )
        if not entries:
            raise ValueError(f"No valid weighted entries found in {fmt} payload.")
        return self.upsert_table(
            CustomTableSpec(
                table_id=table_id,
                title=title,
                kind=kind,
                entries=tuple(entries),
            )
        )
