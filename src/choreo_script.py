"""Choreo script builder – 把 UI 的 pose / action 資料組成 graphen_choreographer 腳本。

純邏輯模組，不依賴 ROS 或 Qt。腳本格式見 graphen_ws/docs/CHOREOGRAPHER.md §2。

資料格式：
    poses:    {pose_name: {group: {joint: rad}}}
    action:   {"interruptible": bool,
               "tracks": {group: [{"pose": name, "t": sec, "interp": ""}, ...]}}

TODO(dep-event): 舊版 action 每一步有 Dep. 欄位（到達時在 joint_events 發布事件），
改成各 group 獨立時間軸後先移除；之後可改為獨立的事件列表，依 PlayChoreo feedback 的
elapsed 觸發。
"""
import hashlib
import json
import re

# 舞曲庫名稱規則：會直接當成機器人端的檔名（CHOREOGRAPHER.md §4.2）
NAME_PATTERN = re.compile(r'^[a-z0-9_-]{1,64}$')

# keyframe 的插值選項；空字串代表沿用腳本預設（DEFAULT_INTERP）
INTERP_OPTIONS = ('', 'linear', 'cubic', 'quintic')
# 腳本沒寫 default_interp 時 controller 使用的插值（CHOREOGRAPHER.md §2.1）
DEFAULT_INTERP = 'quintic'

# s(u)，u ∈ [0, 1]；與 controller 的定義一致（CHOREOGRAPHER.md §2.3）
_EASE = {
    'linear': lambda u: u,
    'cubic': lambda u: u * u * (3.0 - 2.0 * u),
    'quintic': lambda u: u * u * u * (10.0 + u * (-15.0 + 6.0 * u)),
}

# 新增 keyframe 時，預設放在該軌道最後一個 keyframe 之後幾秒
DEFAULT_KEYFRAME_STEP_SEC = 1.0


def is_valid_name(name):
    return bool(NAME_PATTERN.match(name or ''))


def is_action(action):
    """新格式：{"interruptible": bool, "tracks": {group: [keyframe]}}"""
    return isinstance(action, dict) and isinstance(action.get('tracks'), dict)


def _flatten_pose(pose_data):
    """{group: {joint: val}} → {joint: val}"""
    flat = {}
    for joints in pose_data.values():
        for joint, value in joints.items():
            flat[joint] = float(value)
    return flat


def ease(interp, u):
    """
    一段的插值進度 s(u)；interp 是該段「終點」keyframe 的值（§2.2），空字串用 DEFAULT_INTERP。
    u 會限制在 [0, 1]。
    """
    func = _EASE.get(interp or DEFAULT_INTERP)
    if func is None:
        raise ValueError(f"unknown interp '{interp}'")
    return func(min(1.0, max(0.0, u)))


def keyframe_time(keyframe):
    """keyframe 的 t；不合法時丟 ValueError。"""
    raw = keyframe.get('t')
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"t '{raw}' is not a number") from None
    if value < 0.0:
        raise ValueError("t must be >= 0")
    return value


def build_action_script(action, poses):
    """
    把 action 組成腳本：每個有 keyframe 的 group 一條軌道，各自的時間軸共用同一個時鐘。

    keyframe 引用 Pose 頁的 pose，只取該 group 的 joint（choreo 的 pose 允許多出其他 joint）。
    第一個 keyframe 的 t > 0 時從開始播放時的位置走過去；t = 0 代表必須已經在該姿態（§2.2）。

    Raises:
        ValueError：格式不是新格式、沒有 keyframe、pose 不存在或缺 group、t / interp 不合法。
    """
    if not is_action(action):
        raise ValueError("unsupported action format, please recreate it")

    used_poses = {}
    tracks = {}
    for group, keyframes in action['tracks'].items():
        if not keyframes:
            continue

        joints = []
        entries = []
        for row, keyframe in enumerate(keyframes):
            where = f"{group} row {row + 1}"
            pose_name = keyframe.get('pose')
            if pose_name not in poses:
                raise ValueError(f"{where}: pose '{pose_name}' does not exist")
            group_joints = poses[pose_name].get(group)
            if not group_joints:
                raise ValueError(f"{where}: pose '{pose_name}' has no joints of group '{group}'")
            try:
                t = keyframe_time(keyframe)
            except ValueError as e:
                raise ValueError(f"{where}: {e}") from None
            interp = keyframe.get('interp', '') or ''
            if interp not in INTERP_OPTIONS:
                raise ValueError(f"{where}: unknown interp '{interp}'")

            used_poses[pose_name] = _flatten_pose(poses[pose_name])
            joints.extend(j for j in group_joints if j not in joints)
            entry = {'t': t, 'pose': pose_name}
            if interp:
                entry['interp'] = interp
            entries.append(entry)

        entries.sort(key=lambda e: e['t'])
        for prev, cur in zip(entries, entries[1:]):
            if cur['t'] == prev['t']:
                raise ValueError(f"{group}: two keyframes at t = {cur['t']:g} s")

        tracks[group] = {'joints': joints, 'keyframes': entries}

    if not tracks:
        raise ValueError("action has no keyframes")

    script = {'version': 1}
    # 預設 true 不寫入，保持輸出精簡
    if not action.get('interruptible', True):
        script['interruptible'] = False
    script['poses'] = used_poses
    script['tracks'] = tracks
    return script


def build_pose_script(pose_data, duration_sec):
    """單一 pose：每個 group 一條軌道，duration_sec 秒內從目前位置走到該 pose。"""
    duration_sec = float(duration_sec)
    if duration_sec <= 0.0:
        raise ValueError("duration must be greater than 0")

    tracks = {}
    for group, joints in pose_data.items():
        if not joints:
            continue
        tracks[group] = {
            'joints': list(joints.keys()),
            'keyframes': [{
                't': duration_sec,
                'positions': {j: float(v) for j, v in joints.items()},
            }],
        }
    if not tracks:
        raise ValueError("pose contains no joint values")
    return {'version': 1, 'tracks': tracks}


def build_joint_script(joint_name, position_rad, duration_sec):
    """只控制單一關節的腳本（Control 分頁的 joint +/- 使用）。"""
    return build_pose_script({joint_name: {joint_name: position_rad}}, duration_sec)


def build_arm_script(group, joint_names, positions, duration_sec):
    """單一手臂軌道、一個 keyframe 的腳本（Control 分頁的 TCP 單步使用）。"""
    if len(joint_names) != len(positions):
        raise ValueError(
            f"{len(positions)} positions for {len(joint_names)} joints in group '{group}'")
    return build_pose_script({group: dict(zip(joint_names, positions))}, duration_sec)


def serialize(script):
    """
    腳本 → 送給機器人的文字。

    JSON 是合法的 YAML（flow style），控制器端可直接解析，也不需額外安裝 PyYAML。
    輸出必須穩定：同步狀態是比對內容位元組的 sha256。
    """
    return json.dumps(script, indent=2, ensure_ascii=False) + '\n'


def sha256(content):
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def duration(script):
    """整段的長度 = 所有軌道最後一個 t 的最大值。"""
    return max(
        (track['keyframes'][-1]['t'] for track in script.get('tracks', {}).values()
         if track.get('keyframes')),
        default=0.0,
    )
