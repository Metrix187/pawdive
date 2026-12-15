# SPDX-License-Identifier: Apache-2.0
"""config loading. toml in, validated frozen object out, typos rejected."""
from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parent.parent


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SessionCfg(_S):
    fixture_only: bool = True
    stop_hotkey: str = "ctrl+alt+esc"
    primary_monitor_only: bool = True


class CaptureCfg(_S):
    fps: Annotated[float, Field(ge=1, le=30)] = 15
    min_fps: Annotated[float, Field(ge=1, le=30)] = 10
    max_fps: Annotated[float, Field(ge=1, le=30)] = 20
    change_threshold: Annotated[float, Field(gt=0, lt=1)] = 0.004
    change_grid: tuple[int, int] = (192, 108)

    @model_validator(mode="after")
    def _order(self):
        if not (self.min_fps <= self.fps <= self.max_fps):
            raise ValueError("capture fps must sit between min_fps and max_fps")
        return self


class UiaCfg(_S):
    max_elements: Annotated[int, Field(ge=10, le=5000)] = 400
    timeout_s: Annotated[float, Field(gt=0.1, le=10)] = 1.5


class ModelCfg(_S):
    selected: str = "qwen3vl-2b-q4-lean"
    ctx: Annotated[int, Field(ge=1024, le=16384)] = 4096
    image_min_tokens: Annotated[int, Field(ge=64, le=4096)] = 1024
    image_max_tokens: Annotated[int, Field(ge=64, le=4096)] = 2048
    max_output_tokens: Annotated[int, Field(ge=16, le=512)] = 96
    request_timeout_s: Annotated[float, Field(gt=1, le=120)] = 20.0
    gpu_layers: str = "all"
    kv_cache_type: Literal["", "f16", "q8_0"] = "q8_0"
    second_look: bool = True
    second_look_frac: Annotated[float, Field(ge=0.2, le=0.9)] = 0.5
    look_tokens: Annotated[int, Field(ge=256, le=4096)] = 1024
    focus_tokens: Annotated[int, Field(ge=128, le=4096)] = 576
    focus_max_frac: Annotated[float, Field(ge=0.05, le=1.0)] = 0.6
    adjective_check: bool = True


class TextCfg(_S):
    enabled: bool = True
    zooms: tuple[float, ...] = (2.0, 3.0)
    language: str = ""
    check_click_labels: bool = True


class LimitsCfg(_S):
    max_steps: Annotated[int, Field(ge=1, le=50)] = 12
    max_retries_per_state: Annotated[int, Field(ge=0, le=5)] = 2
    task_wall_time_s: Annotated[float, Field(gt=1, le=600)] = 90.0
    max_actions_per_second: Annotated[float, Field(gt=0.1, le=50)] = 12.0
    proposal_max_age_ms: Annotated[int, Field(ge=100, le=60000)] = 8000
    confirm_expiry_s: Annotated[float, Field(gt=1, le=300)] = 30.0


class DeadlinesCfg(_S):
    observing: float = 3.0
    planning: float = 25.0
    executing: float = 6.0
    verifying: float = 1.5


class InputCfg(_S):
    type_char_delay_ms: Annotated[int, Field(ge=0, le=100)] = 4
    manual_move_tolerance_px: Annotated[int, Field(ge=1, le=100)] = 4


class VoiceCfg(_S):
    enabled: bool = True
    mode: Literal["push_to_talk", "continuous"] = "push_to_talk"
    device: str = ""
    tts: bool = False
    endpoint_silence_s: Annotated[float, Field(gt=0.2, le=5)] = 0.6


class PrivacyCfg(_S):
    log_dir: str = "artifacts/logs"
    log_text_content: bool = False
    fixture_diagnostics: bool = False


class PolicyCfg(_S):
    risky_words: tuple[str, ...] = ()
    sensitive_field_words: tuple[str, ...] = ()
    denied_process_names: tuple[str, ...] = ()


class Config(_S):
    session: SessionCfg = SessionCfg()
    capture: CaptureCfg = CaptureCfg()
    uia: UiaCfg = UiaCfg()
    model: ModelCfg = ModelCfg()
    text: TextCfg = TextCfg()
    limits: LimitsCfg = LimitsCfg()
    deadlines_s: DeadlinesCfg = DeadlinesCfg()
    input: InputCfg = InputCfg()
    voice: VoiceCfg = VoiceCfg()
    privacy: PrivacyCfg = PrivacyCfg()
    policy: PolicyCfg = PolicyCfg()

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


def resolve(path: str | Path) -> Path:
    """relative paths are relative to the project root, not wherever the shell happens to be."""
    p = Path(path).expanduser()
    return p if p.is_absolute() else (ROOT / p)


def load_config(path: str | Path | None = None) -> Config:
    base = tomllib.loads((ROOT / "config" / "default.toml").read_text(encoding="utf-8"))
    chosen = resolve(path) if path else (ROOT / "config" / "local.toml")
    if path and not chosen.is_file():
        raise FileNotFoundError(f"config file not found: {chosen}")
    if chosen.is_file():
        over = tomllib.loads(chosen.read_text(encoding="utf-8"))
        for section, vals in over.items():
            if isinstance(vals, dict) and isinstance(base.get(section), dict):
                base[section].update(vals)
            else:
                base[section] = vals
    return Config.model_validate(base)
