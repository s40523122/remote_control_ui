"""Pose 依 session 分檔存放。

    <directory>/<session>.json : {pose_name: {group: {joint: rad}}}

action keyframe 與舞曲腳本以「完整名稱」<session>_<pose_name> 引用 pose。
session 名稱可以含底線，不同的 session / pose 組合可能拼出同一個完整名稱，
因此新增、更名、搬移時都會檢查完整名稱在所有 session 之間唯一。

會改變完整名稱的操作（session 更名、pose 更名、搬移）回傳 {舊完整名稱: 新完整名稱}，
由呼叫端用 data_refs.rename_poses_in_actions 同步 action 的引用。

純邏輯模組，不依賴 Qt 或 ROS。
"""
import fnmatch
import json
import logging
import os
import shutil

from src import data_refs

SEPARATOR = "_"
FILE_SUFFIX = ".json"
# session 名稱直接當成檔名，只允許檔名安全的字元
SESSION_NAME_MAX_LEN = 64
_SESSION_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")

# 舊版 poses.json 遷移規則：沒有前綴的 pose 依 fnmatch 樣式放進對應 session，
# 都不符合的放進 LEGACY_FALLBACK_SESSION
LEGACY_UNPREFIXED_RULES = (("INIT*", "sys"), ("ZERO", "sys"))
LEGACY_FALLBACK_SESSION = "test"
BACKUP_SUFFIX = ".pre-sessions.bak"

_logger = logging.getLogger(__name__)


def full_name(session, pose):
    return f"{session}{SEPARATOR}{pose}"


def validate_session_name(name):
    if not name or len(name) > SESSION_NAME_MAX_LEN or not set(name) <= _SESSION_NAME_CHARS:
        raise ValueError(
            f"Invalid session name '{name}': use 1-{SESSION_NAME_MAX_LEN} characters "
            "of letters, digits, '_' or '-'.")


def validate_pose_name(name):
    if not name or name != name.strip():
        raise ValueError(f"Invalid pose name '{name}': must be non-empty without leading/trailing spaces.")


def _read_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def _write_json(path, data):
    # 先寫暫存檔再取代，寫到一半失敗時不會留下損毀的檔案
    tmp = f"{path}.tmp"
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    os.replace(tmp, path)


class PoseStore:

    def __init__(self, directory):
        self.directory = directory
        self.sessions = {}   # session → {pose: data}，依名稱排序

    # ------------------------------------------------------------------ #
    #  讀取 / 查詢
    # ------------------------------------------------------------------ #

    def load(self):
        sessions = {}
        if os.path.isdir(self.directory):
            for filename in os.listdir(self.directory):
                if not filename.endswith(FILE_SUFFIX):
                    continue
                session = filename[:-len(FILE_SUFFIX)]
                path = os.path.join(self.directory, filename)
                try:
                    validate_session_name(session)
                    data = _read_json(path)
                    if not isinstance(data, dict):
                        raise ValueError("top level is not an object")
                except (OSError, ValueError) as e:
                    _logger.error("Skip pose session file %s: %s", path, e)
                    continue
                sessions[session] = data
        self.sessions = sessions
        self._sort_sessions()
        return self

    def session_names(self):
        return list(self.sessions)

    def poses(self, session):
        return self.sessions.get(session, {})

    def get(self, session, pose):
        return self.sessions.get(session, {}).get(pose)

    def flatten(self):
        """{完整名稱: pose data}，給 action 編輯與腳本組裝使用"""
        return {full_name(s, p): data for s, poses in self.sessions.items() for p, data in poses.items()}

    # ------------------------------------------------------------------ #
    #  Session 操作
    # ------------------------------------------------------------------ #

    def add_session(self, name):
        validate_session_name(name)
        if name in self.sessions:
            raise ValueError(f"Session '{name}' already exists.")
        self._write(name, {})
        self.sessions[name] = {}
        self._sort_sessions()

    def add_session_with_poses(self, name, poses):
        """建立含有 poses 的新 session，只寫一次檔（匯入大量 pose 時逐一 add_pose 會重寫數百次）。"""
        validate_session_name(name)
        if name in self.sessions:
            raise ValueError(f"Session '{name}' already exists.")
        for pose in poses:
            validate_pose_name(pose)
        self._check_free([full_name(name, p) for p in poses])
        self._commit(name, dict(poses))
        self._sort_sessions()

    def rename_session(self, old, new):
        self._require_session(old)
        validate_session_name(new)
        if new in self.sessions:
            raise ValueError(f"Session '{new}' already exists.")
        mapping = {full_name(old, p): full_name(new, p) for p in self.sessions[old]}
        self._check_free(mapping.values(), exclude=mapping.keys())

        self._write(new, self.sessions[old])
        os.remove(self._path(old))
        self.sessions[new] = self.sessions.pop(old)
        self._sort_sessions()
        return mapping

    def delete_session(self, name):
        self._require_session(name)
        path = self._path(name)
        if os.path.exists(path):
            os.remove(path)
        del self.sessions[name]

    # ------------------------------------------------------------------ #
    #  Pose 操作
    # ------------------------------------------------------------------ #

    def add_pose(self, session, pose, data):
        self._require_session(session)
        validate_pose_name(pose)
        self._check_free([full_name(session, pose)])
        self._commit(session, {**self.sessions[session], pose: data})

    def update_pose(self, session, pose, data):
        self._require_pose(session, pose)
        self._commit(session, {**self.sessions[session], pose: data})

    def rename_pose(self, session, old, new):
        self._require_pose(session, old)
        validate_pose_name(new)
        mapping = {full_name(session, old): full_name(session, new)}
        self._check_free(mapping.values(), exclude=mapping.keys())
        self._commit(session, data_refs.rename_key(self.sessions[session], old, new))
        return mapping

    def delete_pose(self, session, pose):
        self._require_pose(session, pose)
        poses = dict(self.sessions[session])
        del poses[pose]
        self._commit(session, poses)

    def move_pose(self, src, pose, dst):
        self._require_pose(src, pose)
        self._require_session(dst)
        if pose in self.sessions[dst]:
            raise ValueError(f"Session '{dst}' already has a pose named '{pose}'.")
        mapping = {full_name(src, pose): full_name(dst, pose)}
        self._check_free(mapping.values(), exclude=mapping.keys())

        src_poses = dict(self.sessions[src])
        data = src_poses.pop(pose)
        # 先寫目標再刪來源：中途失敗最多是兩邊都有，不會遺失 pose
        self._commit(dst, {**self.sessions[dst], pose: data})
        self._commit(src, src_poses)
        return mapping

    # ------------------------------------------------------------------ #
    #  內部
    # ------------------------------------------------------------------ #

    def _path(self, session):
        return os.path.join(self.directory, session + FILE_SUFFIX)

    def _write(self, session, poses):
        os.makedirs(self.directory, exist_ok=True)
        _write_json(self._path(session), poses)

    def _commit(self, session, poses):
        """寫檔成功後才更新記憶體，失敗時兩者保持一致"""
        self._write(session, poses)
        self.sessions[session] = poses

    def _sort_sessions(self):
        self.sessions = dict(sorted(self.sessions.items(), key=lambda kv: kv[0].lower()))

    def _require_session(self, session):
        if session not in self.sessions:
            raise ValueError(f"Session '{session}' does not exist.")

    def _require_pose(self, session, pose):
        self._require_session(session)
        if pose not in self.sessions[session]:
            raise ValueError(f"Pose '{pose}' does not exist in session '{session}'.")

    def _check_free(self, names, exclude=()):
        taken = (set(self.flatten()) - set(exclude)) & set(names)
        if taken:
            raise ValueError(f"Pose name already exists: {', '.join(sorted(taken))}")


# ---------------------------------------------------------------------- #
#  舊版 poses.json 遷移
# ---------------------------------------------------------------------- #

def _legacy_target(name, unprefixed_rules, fallback_session):
    """回傳 (session, pose)：有合法前綴時以第一個 SEPARATOR 切開，完整名稱不變"""
    prefix, sep, rest = name.partition(SEPARATOR)
    if sep and rest:
        try:
            validate_session_name(prefix)
            return prefix, rest
        except ValueError:
            pass
    for pattern, session in unprefixed_rules:
        if fnmatch.fnmatchcase(name, pattern):
            return session, name
    return fallback_session, name


def migrate_legacy(legacy_file, directory, actions_file, *,
                   unprefixed_rules=LEGACY_UNPREFIXED_RULES, fallback_session=LEGACY_FALLBACK_SESSION):
    """
    把舊版單一 poses.json 拆成 session 檔案；只在 directory 不存在且 legacy_file 存在時執行。

    沒有前綴的 pose 會加上 session 前綴而改名，actions_file 中的引用同步更新。
    原檔加上 BACKUP_SUFFIX 保留（actions_file 只在有改動時備份）。
    回傳改名對照 {舊名稱: 新名稱}；未執行時回傳 None；資料有問題時丟 ValueError，不改動任何檔案。
    """
    if os.path.exists(directory) or not os.path.exists(legacy_file):
        return None

    legacy = _read_json(legacy_file)
    if not isinstance(legacy, dict):
        raise ValueError(f"{legacy_file}: top level is not an object")

    sessions = {}
    mapping = {}
    for name, data in legacy.items():
        session, pose = _legacy_target(name, unprefixed_rules, fallback_session)
        new_name = full_name(session, pose)
        if new_name != name:
            mapping[name] = new_name
        sessions.setdefault(session, {})[pose] = data

    new_names = [full_name(s, p) for s, poses in sessions.items() for p in poses]
    duplicates = sorted({n for n in new_names if new_names.count(n) > 1})
    if duplicates:
        raise ValueError(f"Pose names collide after migration: {', '.join(duplicates)}")

    actions = None
    if mapping and os.path.exists(actions_file):
        actions = _read_json(actions_file)
        if not data_refs.rename_poses_in_actions(actions, mapping):
            actions = None

    # 先在暫存資料夾寫好再整個改名，避免留下只寫了一半的 session 資料夾
    tmp_dir = f"{directory}.tmp"
    shutil.rmtree(tmp_dir, ignore_errors=True)
    os.makedirs(tmp_dir)
    for session, poses in sessions.items():
        _write_json(os.path.join(tmp_dir, session + FILE_SUFFIX), poses)
    os.rename(tmp_dir, directory)

    if actions is not None:
        shutil.copy2(actions_file, actions_file + BACKUP_SUFFIX)
        _write_json(actions_file, actions)
    os.rename(legacy_file, legacy_file + BACKUP_SUFFIX)

    _logger.warning("Migrated %d poses from %s into %d sessions under %s (renamed: %s)",
                    len(legacy), legacy_file, len(sessions), directory, mapping or "none")
    return mapping
