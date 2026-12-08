"""Motion CSV 與 action / pose 之間的轉換。

CSV 格式（每列一個 frame，數值單位為 rad）：

    Frame,root_translateX,...,WAIST_Y,L_HIP_P,...,right_pinky_pip_joint
    0,0,...,0,0,...,0.413468

匯入：依 group → joint 對應把欄位分組，每個 group 只在數值改變的 frame 放 keyframe，
每個被選到的 frame 建一個全身 pose。不屬於任何 group 的欄位（root、腿部）忽略並回報。
匯出：依 fps 取樣 action，在 keyframe 之間依 controller 的插值規則計算（choreo_script.ease）。

純邏輯模組，不依賴 Qt 或 ROS。
"""
import csv
import json
import math
import os
from dataclasses import dataclass, field

from src import choreo_script

FRAME_COLUMN = "Frame"

# config/motion_csv.json 沒寫的項目用這裡的值
DEFAULT_CONFIG = {
    # CSV 沒有時間資訊，frame → 秒的換算（匯入 / 匯出對話框的預設值）
    "default_fps": 30.0,
    # 匯入時第一個 keyframe 的 t：機器人從目前位置走到第一個 frame 的時間。
    # t = 0 代表開始時必須已經在該姿態，否則 controller 不會執行
    "lead_in_sec": 2.0,
    # joint 與上一個 keyframe 的差距超過這個值（rad）才視為改變
    "change_tolerance_rad": 1e-4,
    # 同一個值維持至少這麼久（秒）才視為停頓，在改變前補一個 keyframe；
    # 較短的維持段當成取樣間隔，避免在一個 frame 內跳到下一個值
    "hold_min_sec": 0.5,
    # 匯入建立的 pose 名稱，可用 {frame}
    "pose_name_format": "f{frame:04d}",
    # 第一個 keyframe（從目前位置過去）與其餘 keyframe 的 interp；空字串 = 腳本預設 (quintic)。
    # 密集的 keyframe 用 quintic 會在每個 keyframe 停頓，因此其餘預設用 linear
    "import_first_interp": "",
    "import_interp": "linear",
    # 匯出數值的小數位數
    "export_decimals": 6,
    # 匯出的欄位順序（Frame 除外）；action 中出現但不在列表的 joint 附加在最後，
    # 列表中有但 action 沒控制的欄位填 0
    "export_columns": [],
}

# 匯入時 t 的小數位數；需足以區分相鄰 frame
_TIME_DECIMALS = 4
# 匯出換算 frame 數時容許的誤差（frame）；需大於 t 捨入誤差 × fps
_FRAME_EPSILON = 0.01


def load_config(path):
    """讀取設定並以 DEFAULT_CONFIG 補齊；檔案不存在時全部使用預設值，內容不合法時丟 ValueError。"""
    config = dict(DEFAULT_CONFIG)
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError(f"{path}: top level is not an object")
        unknown = set(data) - set(DEFAULT_CONFIG)
        if unknown:
            raise ValueError(f"{path}: unknown keys {sorted(unknown)}")
        config.update(data)

    if not float(config["default_fps"]) > 0.0:
        raise ValueError("default_fps must be greater than 0")
    for key in ("lead_in_sec", "change_tolerance_rad", "hold_min_sec"):
        if float(config[key]) < 0.0:
            raise ValueError(f"{key} must be >= 0")
    for key in ("import_first_interp", "import_interp"):
        if config[key] not in choreo_script.INTERP_OPTIONS:
            raise ValueError(f"{key}: unknown interp '{config[key]}'")
    if "{frame" not in config["pose_name_format"]:
        raise ValueError("pose_name_format must contain {frame}")
    if not isinstance(config["export_columns"], list):
        raise ValueError("export_columns must be a list")
    return config


# ---------------------------------------------------------------------- #
#  CSV 讀寫
# ---------------------------------------------------------------------- #

@dataclass
class MotionTable:
    columns: list          # joint 欄位名稱（不含 Frame）
    frames: list           # frame 編號，嚴格遞增
    rows: list             # 每個 frame 一列，與 columns 對齊的 float


def read_csv(path):
    """讀取 motion CSV；格式不合法時丟 ValueError（訊息含列號）。"""
    # utf-8-sig：容許 Excel 存檔時加上的 BOM
    with open(path, 'r', encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            raise ValueError("file is empty")
        header = [h.strip() for h in header]
        if FRAME_COLUMN not in header:
            raise ValueError(f"missing '{FRAME_COLUMN}' column")
        if len(set(header)) != len(header):
            dup = sorted({h for h in header if header.count(h) > 1})
            raise ValueError(f"duplicate columns: {', '.join(dup)}")

        frame_index = header.index(FRAME_COLUMN)
        columns = [h for i, h in enumerate(header) if i != frame_index]
        frames, rows = [], []
        for line_no, record in enumerate(reader, start=2):
            if not any(cell.strip() for cell in record):
                continue  # 空白列（常見於檔尾）
            if len(record) != len(header):
                raise ValueError(f"line {line_no}: expected {len(header)} values, got {len(record)}")
            try:
                frame = int(float(record[frame_index]))
                values = [float(cell) for i, cell in enumerate(record) if i != frame_index]
            except ValueError:
                raise ValueError(f"line {line_no}: non-numeric value") from None
            if not all(math.isfinite(v) for v in values):
                raise ValueError(f"line {line_no}: value is not finite")
            if frames and frame <= frames[-1]:
                raise ValueError(f"line {line_no}: frame {frame} is not after frame {frames[-1]}")
            frames.append(frame)
            rows.append(values)

    if not frames:
        raise ValueError("file has no frames")
    return MotionTable(columns, frames, rows)


def _format_value(value, decimals):
    text = f"{value:.{decimals}f}".rstrip('0').rstrip('.')
    return "0" if text in ("", "-0") else text


def write_csv(path, columns, values_by_joint, frame_count, decimals):
    """
    values_by_joint: {joint: [每個 frame 的值]}；columns 中沒有值的欄位填 0。
    """
    with open(path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        writer.writerow([FRAME_COLUMN, *columns])
        for i in range(frame_count):
            writer.writerow([i, *(_format_value(values_by_joint[c][i], decimals) if c in values_by_joint
                                  else "0" for c in columns)])


# ---------------------------------------------------------------------- #
#  匯入
# ---------------------------------------------------------------------- #

@dataclass
class ImportResult:
    poses: dict                                          # {pose 名稱: {group: {joint: rad}}}
    action: dict                                         # {"interruptible": ..., "tracks": ...}
    ignored_columns: list = field(default_factory=list)  # 不屬於任何 group 的欄位
    missing_joints: dict = field(default_factory=dict)   # {group: [CSV 中沒有的 joint]}
    duration: float = 0.0


def _select_keyframes(table, indices, fps, tolerance, hold_min_sec):
    """
    回傳一個 group 的 keyframe 列索引（遞增）。

    與「上一個 keyframe」比較而非與前一列比較，緩慢漂移累積超過容差也會被偵測到。
    """
    rows, frames = table.rows, table.frames
    last = len(rows) - 1
    keys = {0, last}
    hold_start = 0
    for i in range(1, len(rows)):
        reference = rows[hold_start]
        if all(abs(rows[i][c] - reference[c]) <= tolerance for c in indices):
            continue
        # 前一個值維持夠久才算停頓：在改變前補一個 keyframe 保持住
        if i - 1 > hold_start and (frames[i - 1] - frames[hold_start]) / fps >= hold_min_sec:
            keys.add(i - 1)
        keys.add(i)
        hold_start = i
    return sorted(keys)


def build_import(table, group_joints, *, fps, lead_in_sec, config, pose_ref=lambda pose: pose):
    """
    把 motion table 轉成 poses 與 action。

    group_joints: {group: [joint]}，決定 CSV 欄位屬於哪條軌道。
    pose_ref: pose 名稱 → keyframe 引用的名稱（例如加上 session 前綴）。

    Raises:
        ValueError：參數不合法，或 CSV 沒有任何屬於 group 的欄位。
    """
    fps = float(fps)
    lead_in_sec = float(lead_in_sec)
    if fps <= 0.0:
        raise ValueError("fps must be greater than 0")
    if lead_in_sec < 0.0:
        raise ValueError("lead-in must be >= 0")

    column_index = {c: i for i, c in enumerate(table.columns)}
    grouped = {}            # group → [(joint, 欄位 index)]
    missing = {}
    used_columns = set()
    for group, joints in group_joints.items():
        present = [(j, column_index[j]) for j in joints if j in column_index]
        if not present:
            continue
        grouped[group] = present
        used_columns.update(j for j, _ in present)
        absent = [j for j in joints if j not in column_index]
        if absent:
            missing[group] = absent
    if not grouped:
        raise ValueError("no CSV column matches a joint of any group")

    tracks_rows = {
        group: _select_keyframes(table, [i for _, i in cols], fps,
                                 float(config["change_tolerance_rad"]), float(config["hold_min_sec"]))
        for group, cols in grouped.items()
    }

    # 被任一 group 選到的 frame 都建一個全身 pose，各 group 的 keyframe 引用同一個 pose
    pose_names = {}
    poses = {}
    for row in sorted(set().union(*tracks_rows.values())):
        name = config["pose_name_format"].format(frame=table.frames[row])
        if name in poses:
            raise ValueError(f"pose_name_format produces duplicate name '{name}'")
        pose_names[row] = name
        poses[name] = {group: {joint: table.rows[row][i] for joint, i in cols}
                       for group, cols in grouped.items()}

    first_frame = table.frames[0]
    tracks = {}
    for group, rows in tracks_rows.items():
        tracks[group] = [
            {
                "pose": pose_ref(pose_names[row]),
                "t": round(lead_in_sec + (table.frames[row] - first_frame) / fps, _TIME_DECIMALS),
                "interp": config["import_first_interp"] if n == 0 else config["import_interp"],
            }
            for n, row in enumerate(rows)
        ]

    return ImportResult(
        poses=poses,
        action={"interruptible": True, "tracks": tracks},
        ignored_columns=[c for c in table.columns if c not in used_columns],
        missing_joints=missing,
        duration=round(lead_in_sec + (table.frames[-1] - first_frame) / fps, _TIME_DECIMALS),
    )


# ---------------------------------------------------------------------- #
#  匯出
# ---------------------------------------------------------------------- #

def _joint_curves(action, poses):
    """{joint: [(t, value, interp)]}，依 t 排序；同一個 joint 只取第一條包含它的軌道。"""
    # 與發佈相同的檢查（pose 存在、t / interp 合法、沒有同時刻的 keyframe），之後不必再驗證
    choreo_script.build_action_script(action, poses)
    curves = {}
    for group, keyframes in action["tracks"].items():
        group_curves = {}
        for keyframe in keyframes:
            t = choreo_script.keyframe_time(keyframe)
            interp = keyframe.get("interp", "") or ""
            for joint, value in poses[keyframe["pose"]][group].items():
                group_curves.setdefault(joint, []).append((t, float(value), interp))
        for joint, points in group_curves.items():
            curves.setdefault(joint, sorted(points, key=lambda p: p[0]))
    return curves


def _evaluate(points, t):
    """第一個 keyframe 之前維持第一個值（假設已在起始姿態），最後一個之後維持最後的值。"""
    if t <= points[0][0]:
        return points[0][1]
    for (t0, v0, _), (t1, v1, interp) in zip(points, points[1:]):
        if t <= t1:
            return v0 + (v1 - v0) * choreo_script.ease(interp, (t - t0) / (t1 - t0))
    return points[-1][1]


def sample_action(action, poses, fps):
    """
    依 fps 取樣 action，從所有軌道最早的 keyframe 開始到最晚的結束（最後一格補到終點）。

    回傳 (frame 數, {joint: [值]})；action 不合法時丟 ValueError。
    """
    fps = float(fps)
    if fps <= 0.0:
        raise ValueError("fps must be greater than 0")
    curves = _joint_curves(action, poses)
    start = min(points[0][0] for points in curves.values())
    end = max(points[-1][0] for points in curves.values())
    # t 以 _TIME_DECIMALS 位小數存放，扣掉捨入誤差再取 ceil，避免剛好整除時多一格
    frame_count = math.ceil((end - start) * fps - _FRAME_EPSILON) + 1
    times = [min(end, start + i / fps) for i in range(frame_count)]
    return frame_count, {joint: [_evaluate(points, t) for t in times] for joint, points in curves.items()}


def export_columns(config, joints):
    """設定的欄位順序，加上 action 中出現但不在設定裡的 joint。"""
    columns = list(config["export_columns"])
    columns.extend(j for j in joints if j not in columns)
    return columns
