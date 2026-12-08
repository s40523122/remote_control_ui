"""
External Interface 頁的啟動指令設定。

分成兩個檔案（與 launch_config 相同的做法）：
- 預設定義（config/external_interface.json，納入版控）：有哪些區域、各區域有哪些指令與預設內容。
- 本機覆寫（config/external_interface_local.json，被 gitignore）：使用者在 UI 上修改過的指令，
  只記錄與預設不同的部分，預設值更新後未修改過的指令會自動套用新預設。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFINITION_FILE = os.path.join(PROJECT_ROOT, "config", "external_interface.json")
OVERRIDES_FILE = os.path.join(PROJECT_ROOT, "config", "external_interface_local.json")


@dataclass
class CommandSpec:
    name: str
    default: str


@dataclass
class SectionSpec:
    key: str
    title: str
    commands: list[CommandSpec]


@dataclass
class CommandOverrides:
    """本機修改過的指令，以 {section_key: {command_name: command}} 儲存。"""
    values: dict[str, dict[str, str]] = field(default_factory=dict)

    def effective(self, section: SectionSpec, command: CommandSpec) -> str:
        return self.values.get(section.key, {}).get(command.name, command.default)

    def set(self, section: SectionSpec, command: CommandSpec, text: str) -> None:
        per_section = self.values.setdefault(section.key, {})
        # 與預設相同時移除覆寫，之後預設值更新才會套用到這台機器
        if text == command.default:
            per_section.pop(command.name, None)
            if not per_section:
                self.values.pop(section.key, None)
        else:
            per_section[command.name] = text


def _parse_section(raw) -> SectionSpec:
    if not isinstance(raw, dict) or not raw.get("key"):
        raise ValueError(f"section entry must be an object with a 'key': {raw!r}")
    commands = []
    for cmd in raw.get("commands", []):
        if not isinstance(cmd, dict) or not cmd.get("name"):
            raise ValueError(f"command in section '{raw['key']}' needs a 'name': {cmd!r}")
        commands.append(CommandSpec(name=str(cmd["name"]), default=str(cmd.get("command", ""))))
    return SectionSpec(key=str(raw["key"]), title=str(raw.get("title", raw["key"])), commands=commands)


def load_definition(path: str = DEFINITION_FILE) -> list[SectionSpec]:
    """讀取並驗證預設定義；格式錯誤時丟出 ValueError，讓 UI 顯示錯誤。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"cannot read {path}: {e}") from e
    return [_parse_section(s) for s in data.get("sections", [])]


def load_overrides(path: str = OVERRIDES_FILE) -> CommandOverrides:
    """讀取本機覆寫；檔案不存在或損毀時回傳空的覆寫，不影響啟動。"""
    if not os.path.exists(path):
        return CommandOverrides()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"[ExternalCommands] Failed to load {path}, using defaults: {e}")
        return CommandOverrides()

    values = {
        section: {name: cmd for name, cmd in cmds.items() if isinstance(cmd, str)}
        for section, cmds in (data.get("overrides") or {}).items()
        if isinstance(cmds, dict)
    }
    return CommandOverrides(values=values)


def save_overrides(overrides: CommandOverrides, path: str = OVERRIDES_FILE) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"overrides": overrides.values}, f, indent=4, ensure_ascii=False)
    except OSError as e:
        print(f"[ExternalCommands] Failed to save {path}: {e}")
