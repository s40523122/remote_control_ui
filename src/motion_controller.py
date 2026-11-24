"""Motion controller – Control 分頁的 joint / TCP 單步控制。

UI 元件透過注入此物件的 instance 來觸發動作：
    Joint：PlayChoreo 試播只控制該關節的腳本。
    TCP：  arm_ik_server/tcp_jog 算出新的關節角 → PlayChoreo 播放。

影子示教開啟時（teach_client.is_shadow_teach()），目標絕對角改發布到示教 viewer 的 set_pose，
不送 PlayChoreo，也不使用 duration（直接設定）。
"""
import math
import threading

from src import choreo_script

# tcp_jog 的 frame：0 = 手腕座標（沿 / 繞手腕目前的軸）、1 = 軀幹座標
TCP_FRAME_WRIST = 0
TCP_FRAME_TORSO = 1

# group → tcp_jog 的 arm 參數
GROUP_TO_ARM = {'right_arm': 'right', 'left_arm': 'left'}

# tcp_jog 回應沒有 joint_names 時使用；順序需與 positions 相同
DEFAULT_ARM_JOINTS = {
    'right': ['R_SHOULDER_P', 'R_SHOULDER_R', 'R_SHOULDER_Y', 'R_ELBOW_Y',
              'R_WRIST_P', 'R_WRIST_Y', 'R_WRIST_R'],
    'left': ['L_SHOULDER_P', 'L_SHOULDER_R', 'L_SHOULDER_Y', 'L_ELBOW_Y',
             'L_WRIST_P', 'L_WRIST_Y', 'L_WRIST_R'],
}


class MotionController:

    def __init__(self, log_callback=None, choreo_client=None, ik_client=None,
                 teach_client=None, tcp_frame=TCP_FRAME_WRIST):
        # PlayChoreo 客戶端（Joint / TCP 共用）
        self.choreo_client = choreo_client
        # 影子示教：需提供 is_shadow_teach()、get_joint(name)、publish_teach_pose({joint: rad})
        self.teach_client = teach_client
        # tcp_jog 客戶端（TCP 使用）
        self.ik_client = ik_client
        self.tcp_frame = tcp_frame
        self._log_callback = log_callback

        if hasattr(self.choreo_client, 'log_callback'):
            self.choreo_client.log_callback = log_callback

        # 每隻手臂上一步成功播放的 positions；None 代表下一步以目前角度為基準
        self._tcp_reference = {arm: None for arm in GROUP_TO_ARM.values()}
        # 正在計算 / 播放中的手臂；reference 尚未更新前不接受下一步
        self._tcp_busy = set()
        self._lock = threading.Lock()

    def log(self, message: str, color: str = "#e0e0e0", level: str = "INFO"):
        """發送訊息到 UI Log 視窗與終端機"""
        if self._log_callback:
            try:
                self._log_callback(message, color)
            except Exception as e:
                print(f"[MotionController] Log callback failed: {e}")
        print(f"[{level}] [MotionController] {message}")

    # ------------------------------------------------------------------ #
    #  Joint control
    # ------------------------------------------------------------------ #

    def joint_plus(self, joint_name: str, target_deg: float, duration_sec: float) -> None:
        """關節正向增量（target_deg 為絕對目標角度）"""
        self._send_joint_target("+", joint_name, target_deg, duration_sec)

    def joint_minus(self, joint_name: str, target_deg: float, duration_sec: float) -> None:
        """關節負向增量（target_deg 為絕對目標角度）"""
        self._send_joint_target("-", joint_name, target_deg, duration_sec)

    def _is_shadow_teach(self) -> bool:
        return self.teach_client is not None and self.teach_client.is_shadow_teach()

    def _send_joint_target(self, sign: str, joint_name: str, target_deg: float, duration_sec: float) -> None:
        if self._is_shadow_teach():
            self.log(f"Joint {sign} | {joint_name} -> {target_deg:.2f} deg (shadow teach set_pose)")
            self.teach_client.publish_teach_pose({joint_name: math.radians(target_deg)})
            return

        self.log(f"Joint {sign} | {joint_name} -> {target_deg:.2f} deg in {duration_sec:.2f}s")

        if self.choreo_client is None:
            self.log("Error: PlayChoreo client not available", color="#ff4444", level="ERROR")
            return

        self.choreo_client.send_joint_target(joint_name, math.radians(target_deg), duration_sec)

    # ------------------------------------------------------------------ #
    #  TCP control
    # ------------------------------------------------------------------ #

    def reset_tcp_reference(self, group_name: str | None = None) -> None:
        """清空 reference，下一步以目前角度為基準。group_name 為 None 時清空所有手臂。"""
        with self._lock:
            if group_name is None:
                for arm in self._tcp_reference:
                    self._tcp_reference[arm] = None
            elif group_name in GROUP_TO_ARM:
                self._tcp_reference[GROUP_TO_ARM[group_name]] = None

    def tcp_step(self, group_name: str, axis: int, delta: float, duration_sec: float,
                 on_done=None) -> bool:
        """
        末端單步：tcp_jog 算關節角 → PlayChoreo 播放；播放成功才更新 reference。

        Args:
            axis: 0 Tx、1 Ty、2 Tz、3 R、4 P、5 Y、6 E
            delta: Tx/Ty/Tz 為 m；R/P/Y/E 為 rad
            on_done: callback(success)，在 ROS executor thread 中呼叫（只在回傳 True 時會被呼叫）。
        Returns:
            是否已送出（group 不支援、client 不存在或該手臂仍在執行中時為 False）。
        """
        arm = GROUP_TO_ARM.get(group_name)
        if arm is None:
            self.log(f"TCP jog is not supported for group '{group_name}'", color="#ff4444", level="ERROR")
            return False
        if self.ik_client is None or self.choreo_client is None:
            self.log("Error: tcp_jog / PlayChoreo client not available", color="#ff4444", level="ERROR")
            return False

        shadow_teach = self._is_shadow_teach()

        with self._lock:
            if arm in self._tcp_busy:
                self.log(f"TCP jog [{arm}] is still running, step ignored", color="#ffaa00", level="WARN")
                return False
            reference = self._tcp_reference[arm]
            if reference is None and shadow_teach:
                # server 的「目前角度」不一定是示教姿態，第一步明確以示教姿態為基準
                reference = self._teach_arm_positions(arm)
                if reference is None:
                    return False
            self._tcp_busy.add(arm)

        target = "shadow teach set_pose" if shadow_teach else f"{duration_sec:.2f}s"
        self.log(f"TCP jog [{arm}] axis={axis} delta={delta:.4f} ({target})")

        def finish(success):
            with self._lock:
                self._tcp_busy.discard(arm)
            if on_done:
                on_done(success)

        def on_jog(success, message, positions, max_joint_delta, joint_names):
            if not success:
                # 不播放、reference 不更新，直接把原因給操作者
                self.log(f"TCP jog [{arm}] failed: {message}", color="#ff4444", level="WARN")
                finish(False)
                return

            names = joint_names or DEFAULT_ARM_JOINTS[arm]
            try:
                content = choreo_script.serialize(
                    choreo_script.build_arm_script(group_name, names, positions, duration_sec))
            except ValueError as e:
                self.log(f"TCP jog [{arm}] invalid result: {e}", color="#ff4444", level="ERROR")
                finish(False)
                return

            self.log(f"TCP jog [{arm}] solved, max joint delta {max_joint_delta:.4f} rad")

            if shadow_teach:
                # reference 的順序固定為 DEFAULT_ARM_JOINTS，回應順序不同時不能沿用為下一步基準
                if list(names) != DEFAULT_ARM_JOINTS[arm]:
                    self.log(f"TCP jog [{arm}] joint order differs from default, reference reset",
                             color="#ffaa00", level="WARN")
                    new_reference = None
                else:
                    new_reference = list(positions)
                self.teach_client.publish_teach_pose(dict(zip(names, positions)))
                with self._lock:
                    self._tcp_reference[arm] = new_reference
                finish(True)
                return

            def on_played(played, _message):
                # Already playing this, not restarted 也是 success=True，視為成功
                if played:
                    with self._lock:
                        self._tcp_reference[arm] = list(positions)
                finish(played)

            self.choreo_client.play(content=content, on_done=on_played)

        self.ik_client.tcp_jog(arm, axis, delta, self.tcp_frame, reference, on_jog)
        return True

    def _teach_arm_positions(self, arm: str) -> list[float] | None:
        """以示教姿態組出 tcp_jog 的 reference（順序同 DEFAULT_ARM_JOINTS）。"""
        positions = []
        for name in DEFAULT_ARM_JOINTS[arm]:
            value = self.teach_client.get_joint(name)
            if value is None:
                self.log(f"TCP jog [{arm}] shadow teach state of {name} not received yet",
                         color="#ff4444", level="ERROR")
                return None
            positions.append(value)
        return positions
