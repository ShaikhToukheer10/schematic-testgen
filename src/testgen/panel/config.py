"""Optional panel YAML. Missing continuity limit is left unconfirmed."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from testgen.panel.errors import PanelError


@dataclass(frozen=True)
class PanelConfig:
    panel_name: str | None = None
    revision: str | None = None
    project: str | None = None
    panel_ref: str | None = None
    continuity_limit_ohm: float | None = None


def load_panel_config(path: Path | None) -> PanelConfig:
    if path is None:
        return PanelConfig()
    file = Path(path)
    if not file.is_file():
        raise PanelError(f"Panel config not found: {file}")
    text = file.read_text(encoding="utf-8")
    if file.suffix.lower() in {".yaml", ".yml"}:
        import yaml

        payload = yaml.safe_load(text) or {}
    else:
        payload = json.loads(text)
    if not isinstance(payload, dict):
        raise PanelError("Panel config must be a JSON or YAML object.")
    limit = payload.get("continuity_limit_ohm")
    if limit is not None:
        try:
            limit = float(limit)
        except (TypeError, ValueError) as exc:
            raise PanelError("continuity_limit_ohm must be a number.") from exc
        if limit <= 0:
            raise PanelError("continuity_limit_ohm must be greater than zero.")
    panel_ref = payload.get("panel_ref")
    return PanelConfig(
        panel_name=_optional_str(payload.get("panel_name")),
        revision=_optional_str(payload.get("revision")),
        project=_optional_str(payload.get("project")),
        panel_ref=_optional_str(panel_ref),
        continuity_limit_ohm=limit,
    )


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
