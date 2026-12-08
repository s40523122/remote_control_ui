"""
Launch 指令設定：讀取參數定義與本機選擇，組合出要執行的 ros2 launch 指令。

分成兩個檔案：
- 參數定義（config/launch_config.json，納入版控）：有哪些參數、可選值與預設值。
  之後新增參數只要在 "params" 補一筆，UI 會自動產生對應的控制項。
- 本機選擇（ui/pages/cmd_config.json，被 gitignore）：上次選的模式、參數值、
  extra args，以及本機覆寫的 setup 檔 / package / launch 檔。
"""
from __future__ import annotations

import json
import os
import shlex
from dataclasses import dataclass, field
from typing import Any

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFINITION_FILE = os.path.join(PROJECT_ROOT, "config", "launch_config.json")
# 沿用舊版 cmd_config.json 的位置，舊的 sim_cmd / real_cmd 欄位會被忽略
SELECTION_FILE = os.path.join(PROJECT_ROOT, "ui", "pages", "cmd_config.json")

MODES = ("sim", "real")
PARAM_TYPES = ("choice", "bool")
# 可在本機覆寫的定義欄位
PATH_KEYS = ("setup_file", "package", "launch_file")


@dataclass
class ParamSpec:
    """單一 launch 參數的定義。options / default 可以是單一值，或依模式分開給的 dict。"""
    name: str
    type: str
    options: list[str] | dict[str, list[str]] = field(default_factory=list)
    default: Any = None

    @property
    def mode_dependent(self) -> bool:
        return isinstance(self.options, dict) or isinstance(self.default, dict)

    def options_for(self, mode: str) -> list[str]:
        if isinstance(self.options, dict):
            return list(self.options.get(mode, []))
        return list(self.options)

    def default_for(self, mode: str) -> Any:
        default = self.default.get(mode) if isinstance(self.default, dict) else self.default
        if self.type == "bool":
            return bool(default)
        options = self.options_for(mode)
        return default if default in options else (options[0] if options else "")

    def normalize(self, value: Any, mode: str) -> Any:
        """把讀進來的值校正成合法值；不合法時退回預設值（例如設定檔移除了某個選項）。"""
        if self.type == "bool":
            return value if isinstance(value, bool) else self.default_for(mode)
        return value if value in self.options_for(mode) else self.default_for(mode)

    def to_arg(self, value: Any) -> str:
        text = ("true" if value else "false") if self.type == "bool" else str(value)
        return f"{self.name}:={shlex.quote(text)}"


@dataclass
class LaunchDefinition:
    setup_file: str
    package: str
    launch_file: str
    params: list[ParamSpec]
    extra_args: str = ""


@dataclass
class LaunchSelection:
    """使用者在本機的選擇。mode-dependent 參數的值依模式分開存，切換模式時各自保留。"""
    mode: str = "sim"
    values: dict[str, Any] = field(default_factory=dict)
    extra_args: str | None = None
    path_overrides: dict[str, str] = field(default_factory=dict)

    def get_value(self, spec: ParamSpec, mode: str | None = None) -> Any:
        mode = mode or self.mode
        raw = self.values.get(spec.name)
        if spec.mode_dependent:
            raw = raw.get(mode) if isinstance(raw, dict) else None
        return spec.normalize(raw, mode)

    def set_value(self, spec: ParamSpec, value: Any, mode: str | None = None) -> None:
        mode = mode or self.mode
        if spec.mode_dependent:
            per_mode = self.values.get(spec.name)
            if not isinstance(per_mode, dict):
                per_mode = {}
            per_mode[mode] = value
            self.values[spec.name] = per_mode
        else:
            self.values[spec.name] = value

    def effective_path(self, definition: LaunchDefinition, key: str) -> str:
        override = self.path_overrides.get(key)
        return override if override else getattr(definition, key)

    def effective_extra_args(self, definition: LaunchDefinition) -> str:
        return definition.extra_args if self.extra_args is None else self.extra_args


def _parse_param(raw: Any) -> ParamSpec:
    if not isinstance(raw, dict) or not raw.get("name"):
        raise ValueError(f"param entry must be an object with a 'name': {raw!r}")
    spec = ParamSpec(
        name=str(raw["name"]),
        type=raw.get("type", "choice"),
        options=raw.get("options", []),
        default=raw.get("default"),
    )
    if spec.type not in PARAM_TYPES:
        raise ValueError(f"param '{spec.name}' has unknown type '{spec.type}'")
    if spec.type == "choice":
        option_lists = spec.options.values() if isinstance(spec.options, dict) else [spec.options]
        if not all(isinstance(opts, list) and opts for opts in option_lists):
            raise ValueError(f"param '{spec.name}' needs a non-empty 'options' list")
    return spec


def load_definition(path: str = DEFINITION_FILE) -> LaunchDefinition:
    """讀取並驗證參數定義；格式錯誤時丟出 ValueError，讓 UI 顯示錯誤而不是默默用錯的指令。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"cannot read {path}: {e}") from e

    for key in ("package", "launch_file"):
        if not data.get(key):
            raise ValueError(f"'{key}' is required in {path}")

    return LaunchDefinition(
        setup_file=data.get("setup_file", ""),
        package=data["package"],
        launch_file=data["launch_file"],
        params=[_parse_param(p) for p in data.get("params", [])],
        extra_args=data.get("extra_args", ""),
    )


def load_selection(path: str = SELECTION_FILE) -> LaunchSelection:
    """讀取本機選擇；檔案不存在或損毀時回傳預設值，不影響啟動。"""
    if not os.path.exists(path):
        return LaunchSelection()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"[LaunchConfig] Failed to load {path}, using defaults: {e}")
        return LaunchSelection()

    mode = data.get("mode", "sim")
    extra_args = data.get("extra_args")
    return LaunchSelection(
        mode=mode if mode in MODES else "sim",
        values=data.get("values") if isinstance(data.get("values"), dict) else {},
        extra_args=extra_args if isinstance(extra_args, str) else None,
        path_overrides={
            k: v for k, v in (data.get("path_overrides") or {}).items()
            if k in PATH_KEYS and isinstance(v, str) and v
        },
    )


def save_selection(selection: LaunchSelection, path: str = SELECTION_FILE) -> None:
    data = {
        "mode": selection.mode,
        "values": selection.values,
        "extra_args": selection.extra_args,
        "path_overrides": selection.path_overrides,
    }
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
    except OSError as e:
        print(f"[LaunchConfig] Failed to save {path}: {e}")


def build_command(definition: LaunchDefinition, selection: LaunchSelection) -> str:
    """組合出完整的 shell 指令，例如 `source <setup> && ros2 launch <pkg> <file> a:=b ...`。"""
    parts = [
        "ros2", "launch",
        shlex.quote(selection.effective_path(definition, "package")),
        shlex.quote(selection.effective_path(definition, "launch_file")),
    ]
    parts += [spec.to_arg(selection.get_value(spec)) for spec in definition.params]
    # extra args 由使用者自行撰寫，原樣附加，不做引號處理
    extra = selection.effective_extra_args(definition).strip()
    if extra:
        parts.append(extra)
    command = " ".join(parts)

    setup_file = selection.effective_path(definition, "setup_file").strip()
    if setup_file:
        # shlex.quote 會讓 ~ 失去展開效果，所以先自行展開家目錄
        command = f"source {shlex.quote(os.path.expanduser(setup_file))} && {command}"
    return command
