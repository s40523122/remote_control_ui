"""Choreo Manager – graphen switch_group_controller 編舞介面的客戶端。

介面定義見 graphen_ws/docs/CHOREOGRAPHER.md §4：
    play_choreo     action   依名稱播放已發佈的舞曲，或帶內容試播
    publish_choreo  service  發佈到機器人的舞曲庫
    list_choreos    service  已發佈的名稱與 sha256
    switch_mode     action   停止（切到系統模式 stop）
"""
import threading

from action_msgs.msg import GoalStatus
from rclpy.action import ActionClient
from rclpy.node import Node
from std_msgs.msg import String

from graphen_interfaces.action import PlayChoreo, SwitchMode
from graphen_interfaces.msg import PlaybackOptions
from graphen_interfaces.srv import ListChoreos, PublishChoreo

from src import choreo_script

# stop() 結束等待中播放時的 message；UI 據此判斷是使用者主動停止，不必跳錯誤視窗
STOPPED_MESSAGE = "Stopped"

# 控制器就緒檢查與播放共用的 action 名稱（ControllerProbe 亦使用）
DEFAULT_PLAY_ACTION = '/switch_group_controller/play_choreo'


class Playback:
    """一次播放請求的狀態，供呼叫端阻塞等待（done）或非同步接收結果（on_done）。"""

    def __init__(self, label, history=None, on_done=None):
        self.label = label
        self.done = threading.Event()
        self.success = False
        self.message = ''
        self.goal_handle = None
        self.history = history  # (action_name, source) 或 None
        self.on_done = on_done


class ChoreoManager(Node):

    def __init__(self, action_logger=None,
                 play_action=DEFAULT_PLAY_ACTION,
                 switch_mode_action='/switch_group_controller/switch_mode',
                 publish_service='/switch_group_controller/publish_choreo',
                 list_service='/switch_group_controller/list_choreos',
                 stop_mode='stop',
                 teach_mode='teach',
                 event_topic='joint_events'):
        super().__init__('choreo_manager')
        self.action_logger = action_logger
        self.play_action = play_action
        self.stop_mode = stop_mode
        self.teach_mode = teach_mode
        self.log_callback = None  # 用於將訊息傳回 UI

        self._lock = threading.Lock()
        self._active = None  # 目前等待中的 Playback

        self._play_client = ActionClient(self, PlayChoreo, play_action)
        self._switch_client = ActionClient(self, SwitchMode, switch_mode_action)
        self._publish_client = self.create_client(PublishChoreo, publish_service)
        self._list_client = self.create_client(ListChoreos, list_service)
        self._event_pub = self.create_publisher(String, event_topic, 10)

        # UI 啟動時以 switch_group_controller 的 PlayChoreo 介面作為控制器就緒的檢查
        self.get_logger().info(f"Waiting for PlayChoreo server '{play_action}'...")
        self._play_client.wait_for_server()
        self.get_logger().info(f"PlayChoreo server '{play_action}' is ready")

    def _log(self, msg, color="#e0e0e0", level="info"):
        # rclpy 以「呼叫位置（檔案+行號）」快取 severity，同一行用不同等級會丟 ValueError，
        # 因此每個等級必須各自在不同行呼叫
        logger = self.get_logger()
        if level in ("warn", "warning"):
            logger.warning(msg)
        elif level == "error":
            logger.error(msg)
        elif level == "debug":
            logger.debug(msg)
        else:
            logger.info(msg)
        if self.log_callback:
            self.log_callback(msg, color)

    # ------------------------------------------------------------------ #
    #  Play
    # ------------------------------------------------------------------ #

    def play(self, name=None, content=None, *,
             on_same=PlaybackOptions.ON_SAME_RESTART_IF_FINISHED,
             history=None, on_done=None):
        """
        播放編舞：name（已發佈）與 content（試播）擇一。

        一律 wait_until_finished：進入時的檢查失敗（§3.3）才會反映在結果上，
        也才收得到 feedback（elapsed）。

        Args:
            on_same: 預設 RESTART_IF_FINISHED，連按不會讓動作從頭抖動，播完後可重播。
            history: (action_name, source)，寫入 action_logger 的歷史紀錄。
            on_done: callback(success, message)，在 ROS executor thread 中呼叫。
        Returns:
            Playback
        """
        label = name if name else '(preview)'
        pb = Playback(label, history, on_done)

        if bool(name) == bool(content):
            self._finish(pb, False, "Either name or content must be given")
            return pb

        if not self._play_client.server_is_ready():
            self._finish(pb, False, f"PlayChoreo server '{self.play_action}' is not available")
            return pb

        goal = PlayChoreo.Goal()
        if name:
            goal.name = name
        else:
            goal.content = content
        goal.options.on_same = on_same
        goal.options.wait_until_finished = True

        if history and self.action_logger:
            self.action_logger.log_start(*history)

        with self._lock:
            self._active = pb

        self._log(f"Play choreo [ {label} ]", "#00aaff")
        future = self._play_client.send_goal_async(
            goal, feedback_callback=lambda fb: self._on_feedback(pb, fb))
        future.add_done_callback(lambda f: self._on_goal_response(pb, f))
        return pb

    def send_joint_target(self, joint_name, position_rad, duration_sec):
        """Control 分頁的單關節移動：試播只控制該關節的腳本。"""
        content = choreo_script.serialize(
            choreo_script.build_joint_script(joint_name, position_rad, duration_sec))
        self._log(f"Send joint target: {joint_name} -> {position_rad:.4f} rad in {duration_sec:.2f}s",
                  "#00aaff")
        return self.play(content=content)

    def _on_feedback(self, pb, feedback_msg):
        # TODO(dep-event): 之後恢復 action 事件時，在這裡依 elapsed 把到時間的事件發布到 joint_events
        elapsed = feedback_msg.feedback.feedback.elapsed
        self.get_logger().debug(f"Choreo [ {pb.label} ] elapsed {elapsed:.2f}s")

    def _on_goal_response(self, pb, future):
        try:
            goal_handle = future.result()
        except Exception as e:
            self._finish(pb, False, f"PlayChoreo send goal error: {e}")
            return

        if not goal_handle.accepted:
            # 被拒絕：name / content 未擇一、名稱不合規則，或 controller 不在 active
            self._finish(pb, False, "PlayChoreo goal rejected")
            return

        pb.goal_handle = goal_handle
        goal_handle.get_result_async().add_done_callback(lambda f: self._on_result(pb, f))

    def _on_result(self, pb, future):
        try:
            result = future.result().result.result
        except Exception as e:
            self._finish(pb, False, f"PlayChoreo result error: {e}")
            return

        self._finish(pb, result.success, result.message)

    def _finish(self, pb, success, message):
        # stop() 與 result callback 可能同時到達，只處理第一次
        with self._lock:
            if pb.done.is_set():
                return
            pb.success = success
            pb.message = message
            pb.done.set()
            if self._active is pb:
                self._active = None

        if success:
            self._log(f"Choreo [ {pb.label} ] finished: {message or 'success'}", "#00ffaa")
        else:
            # message 會說明控制器端拒絕的原因（檢查不通過、不可中斷、被取代等）
            self._log(f"Choreo [ {pb.label} ] failed: {message}", "#ff4444", "warn")

        if pb.history and self.action_logger:
            self.action_logger.log_end(*pb.history, "Success" if success else "Stopped/Failed")

        if pb.on_done:
            pb.on_done(success, message)

    # ------------------------------------------------------------------ #
    #  Stop
    # ------------------------------------------------------------------ #

    def stop(self):
        """
        停止動作：切到系統模式 stop（任何時候都有效，不受 interruptible 限制）。

        PlayChoreo 的 cancel 只會停止等待、不會停止動作，所以必須送 switch_mode。
        """
        self._log("Stop: switch to mode 'stop'", "#ff1111", "warn")

        if self._switch_client.server_is_ready():
            goal = SwitchMode.Goal()
            goal.mode = self.stop_mode
            self._switch_client.send_goal_async(goal).add_done_callback(self._on_stop_response)
        else:
            self._log("SwitchMode server is not available, cannot stop", "#ff4444", "error")

        with self._lock:
            pb = self._active
        if pb is not None:
            if pb.goal_handle is not None:
                pb.goal_handle.cancel_goal_async()
            self._finish(pb, False, STOPPED_MESSAGE)

        self._event_pub.publish(String(data="EMERGENCY_STOP"))

    def _on_stop_response(self, future):
        try:
            goal_handle = future.result()
        except Exception as e:
            self._log(f"Stop request error: {e}", "#ff4444", "error")
            return
        if not goal_handle.accepted:
            self._log("Stop request rejected", "#ff4444", "error")

    # ------------------------------------------------------------------ #
    #  Switch mode
    # ------------------------------------------------------------------ #

    def switch_mode(self, mode, on_done=None):
        """
        切換 switch_group_controller 的系統模式（例如 teach / stop）。

        on_done(success, message) 會在 executor 執行緒中呼叫，UI 端需自行轉回 GUI 執行緒。
        """
        def done(success, message):
            color = "#00ffaa" if success else "#ff4444"
            self._log(f"Switch mode '{mode}': {message}", color, "info" if success else "error")
            if on_done:
                on_done(success, message)

        if not self._switch_client.server_is_ready():
            done(False, "SwitchMode server is not available")
            return

        goal = SwitchMode.Goal()
        goal.mode = mode

        def on_result(f):
            try:
                wrapped = f.result()
            except Exception as e:
                done(False, f"result error: {e}")
                return
            if wrapped.status != GoalStatus.STATUS_SUCCEEDED:
                done(False, f"goal ended with status {wrapped.status}")
                return
            # 結果欄位依介面而定；有 success / message 就採用
            result = wrapped.result
            success = bool(getattr(result, 'success', True))
            message = getattr(result, 'message', '') or ("done" if success else "failed")
            done(success, message)

        def on_response(f):
            try:
                goal_handle = f.result()
            except Exception as e:
                done(False, f"request error: {e}")
                return
            if not goal_handle.accepted:
                done(False, "goal rejected")
                return
            goal_handle.get_result_async().add_done_callback(on_result)

        self._log(f"Switch mode: '{mode}'")
        self._switch_client.send_goal_async(goal).add_done_callback(on_response)

    # ------------------------------------------------------------------ #
    #  Library
    # ------------------------------------------------------------------ #

    def publish(self, name, content, on_done=None):
        """發佈到舞曲庫（同名覆寫）。on_done(success, message, sha256)"""
        def done(success, message, sha=''):
            color = "#00ffaa" if success else "#ff4444"
            self._log(f"Publish choreo [ {name} ]: {message or ('success' if success else 'failed')}",
                      color, "info" if success else "warn")
            if on_done:
                on_done(success, message, sha)

        if not self._publish_client.service_is_ready():
            done(False, "publish_choreo service is not available")
            return

        future = self._publish_client.call_async(PublishChoreo.Request(name=name, content=content))

        def on_response(f):
            try:
                res = f.result()
            except Exception as e:
                done(False, f"publish_choreo error: {e}")
                return
            done(res.success, res.message, res.sha256)

        future.add_done_callback(on_response)

    def list_choreos(self, on_done):
        """已發佈的舞曲。on_done(success, {name: sha256})"""
        if not self._list_client.service_is_ready():
            on_done(False, {})
            return

        future = self._list_client.call_async(ListChoreos.Request())

        def on_response(f):
            try:
                res = f.result()
            except Exception as e:
                self.get_logger().warn(f"list_choreos error: {e}")
                on_done(False, {})
                return
            on_done(True, dict(zip(res.names, res.sha256)))

        future.add_done_callback(on_response)
