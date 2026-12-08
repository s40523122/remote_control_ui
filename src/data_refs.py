"""pose / action / set 之間以名稱互相引用，更名時用這裡的函式同步更新引用。

    action: {"interruptible": bool, "tracks": {group: [{"pose": name, ...}]}}
    set:    [action_name, ...]

只處理記憶體中的 dict，讀寫檔案由呼叫端負責。
"""


def rename_key(data, old, new):
    """回傳 key 更名後的新 dict，保持原本順序（Set / Action 的順序即外部使用的編號）。"""
    return {(new if key == old else key): value for key, value in data.items()}


def rename_poses_in_actions(actions, mapping):
    """依 {舊名稱: 新名稱} 更新所有 keyframe 引用的 pose（原地修改），回傳受影響的 action 數。"""
    changed = 0
    for action in actions.values():
        tracks = action.get("tracks") if isinstance(action, dict) else None
        if not isinstance(tracks, dict):
            continue  # 舊格式 action 不處理
        hit = False
        for keyframes in tracks.values():
            for keyframe in keyframes:
                new = mapping.get(keyframe.get("pose"))
                if new is not None:
                    keyframe["pose"] = new
                    hit = True
        changed += hit
    return changed


def rename_action_in_sets(sets, old, new):
    """把所有 set 中的 action 從 old 改為 new（原地修改），回傳受影響的 set 數。"""
    changed = 0
    for name, actions in sets.items():
        if old in actions:
            sets[name] = [new if a == old else a for a in actions]
            changed += 1
    return changed
