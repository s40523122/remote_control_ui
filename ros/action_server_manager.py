import os
import json
import time
import threading
import random

import rclpy
from rclpy.node import Node
from rclpy.action import ActionServer, CancelResponse
from rclpy.action.server import GoalResponse

from example_interfaces.action import Fibonacci
from PySide6.QtCore import QObject, Signal
from std_msgs.msg import Int32


POSES_FILE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "poses.json"
)

ACTIONS_FILE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "actions.json"
)

SETS_FILE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "sets.json"
)

SETTINGS_FILE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "settings.json"
)


class ActionServerManager(Node, QObject):
    """
    ROS 2 Node running 5 Action Servers.

    Task priority:

        1. Listen / finger_state       HIGH
        2. ROS 2 Action                MEDIUM
        3. Timeout Action              LOW

    Listen behavior:

        - If Timeout is running:
              stop Timeout -> execute Listen immediately

        - If ROS 2 Action is running:
              wait for ROS 2 Action to finish
              -> execute Listen immediately

        - If nothing is running:
              execute Listen immediately
    """

    # UI alert
    alert_triggered = Signal(str)

    def __init__(self, ros_context):
        Node.__init__(self, 'action_server_manager')
        QObject.__init__(self)

        self.ros_context = ros_context

        self.finger_trick_time = 0

        # ==========================================================
        # Thread safety / task state
        # ==========================================================

        self._lock = threading.RLock()

        # 是否暫停接受新的 ROS Action
        self._suspended = False

        # 是否有任何任務正在執行
        self._is_executing = False

        # 目前任務來源
        #
        # None
        # "ROS Action"
        # "Timeout"
        # "Listen"
        #
        self._current_task_source = None

        # ==========================================================
        # Timeout task control
        # ==========================================================

        # Timeout 被 Listen 優先任務要求停止
        self._timeout_cancel_event = threading.Event()

        # ==========================================================
        # Listen task control
        # ==========================================================

        # Listen 是否等待執行
        self._pending_listen = False

        # Listen 是否正在執行
        self._listen_running = False

        # 等待閒置動作結束的 Action
        self._wait_action_order = None

        # ==========================================================
        # JSON cache
        # ==========================================================

        self._cached_poses = {}
        self._cached_actions = {}
        self._cached_sets = {}

        self._last_poses_mtime = 0
        self._last_actions_mtime = 0
        self._last_sets_mtime = 0

        # ==========================================================
        # Retry settings
        # ==========================================================

        self.retry_on_failure = False
        self.max_retry_count = 3

        self.load_settings()

        # ==========================================================
        # Original states
        # ==========================================================

        self.is_cheese = False

        # 遞出名條相關
        self.trajectoring = False
        self.wait_for_catch = False

        # ==========================================================
        # Finger state subscriber
        # ==========================================================

        self.finger_state_sub = self.create_subscription(
            Int32,
            '/right_hand/finger_state',
            self.listener_callback,
            10
        )

        # ==========================================================
        # Action Servers
        # ==========================================================

        self._servers = {}

        action_mapping = {
            'wave_hand': (
                'gui_wave_hand',
                self.execute_wave_hand
            ),

            'chating': (
                'gui_chating',
                self.execute_chating
            ),

            'standby': (
                'gui_standby',
                self.execute_standby
            ),

            'business_card': (
                'gui_business_card',
                self.execute_business_card
            ),

            'play_set': (
                'gui_play_set',
                self.execute_play_set
            ),
        }

        for key, (topic, executor) in action_mapping.items():

            self._servers[key] = ActionServer(
                self,
                Fibonacci,
                topic,
                execute_callback=executor,
                goal_callback=self._goal_callback,
                cancel_callback=self._cancel_callback,
            )

        self.get_logger().info(
            "Action Server Manager 順利啟動，"
            "5 個 Action Server 已就緒。"
        )

    # ==============================================================
    # ROS Action goal handling
    # ==============================================================

    def _goal_callback(self, goal_request):
        """
        ROS 2 Action Goal 接收判斷。

        Listen 是最高優先級。

        規則：

        - Suspended           -> Reject
        - Listen 執行中       -> Reject
        - Listen 等待中       -> Reject
        - 其他 Action 執行中  -> 最多等待 x 秒
        - 任務完成            -> 立即接受新的 Goal
        - 5 秒仍未完成        -> Reject
        """

        wait_timeout = 10.0
        check_interval = 0.05
        elapsed = 0.0

        # ======================================================
        # 第一階段：檢查 Listen / Suspended
        # ======================================================

        with self._lock:

            if self._suspended:
                self.get_logger().warn(
                    "Action Server 已被掛起，"
                    "拒絕新的 Goal 請求。"
                )
                return GoalResponse.REJECT

            if self._listen_running:
                self.get_logger().warn(
                    "Listen 優先任務正在執行，"
                    "拒絕新的 ROS Action。"
                )
                return GoalResponse.REJECT

            if self._pending_listen:
                self.get_logger().warn(
                    "Listen 優先任務正在等待，"
                    "拒絕新的 ROS Action。"
                )
                return GoalResponse.REJECT

        # ======================================================
        # 第二階段：
        # 如果目前有其他 Action，最多等待 5 秒
        # ======================================================

        while elapsed < wait_timeout:

            with self._lock:

                # Listen 在等待期間出現
                if self._listen_running:
                    self.get_logger().warn(
                        "等待期間 Listen 開始執行，"
                        "拒絕新的 ROS Action。"
                    )
                    return GoalResponse.REJECT

                if self._pending_listen:
                    self.get_logger().warn(
                        "等待期間 Listen 進入等待狀態，"
                        "拒絕新的 ROS Action。"
                    )
                    return GoalResponse.REJECT

                # ==================================================
                # 沒有其他任務了
                # ==================================================

                if not self._is_executing:

                    self._is_executing = True
                    self._current_task_source = "ROS Action"

                    self.get_logger().info(
                        "目前沒有其他任務，"
                        "接受新的 ROS 2 Action Goal。"
                    )

                    return GoalResponse.ACCEPT

            # ==================================================
            # 還有任務執行中
            # 放掉 lock 後再等待
            # ==================================================

            time.sleep(check_interval)
            elapsed += check_interval

        # ======================================================
        # 等待超過 5 秒
        # ======================================================

        self.get_logger().warn(
            f"等待目前任務完成超過 {elapsed} 秒，"
            "拒絕新的 ROS 2 Action Goal。"
        )

        return GoalResponse.REJECT

    def _cancel_callback(self, cancel_request):
        """
        接受 ROS Action Cancel。
        """

        self.get_logger().info(
            "收到 ROS 2 Action Cancel 請求，接受 Cancel。"
        )

        return CancelResponse.ACCEPT

    # ==============================================================
    # Settings
    # ==============================================================

    def load_settings(self):

        if not os.path.exists(SETTINGS_FILE):
            return

        try:

            with open(
                SETTINGS_FILE,
                'r',
                encoding='utf-8'
            ) as f:

                data = json.load(f)

            self.retry_on_failure = data.get(
                "retry_on_failure",
                False
            )

            self.max_retry_count = data.get(
                "max_retry_count",
                3
            )

        except Exception as e:

            self.get_logger().error(
                f"Error loading settings: {e}"
            )

    def save_settings(self):

        try:

            data = {
                "retry_on_failure": self.retry_on_failure,
                "max_retry_count": self.max_retry_count,
            }

            with open(
                SETTINGS_FILE,
                'w',
                encoding='utf-8'
            ) as f:

                json.dump(
                    data,
                    f,
                    indent=4
                )

        except Exception as e:

            self.get_logger().error(
                f"Error saving settings: {e}"
            )

    # ==============================================================
    # JSON cache
    # ==============================================================

    def load_actions_and_poses(self):
        """
        只有 JSON 檔案修改時間改變時才重新讀取。
        """

        with self._lock:

            try:

                # --------------------------------------------------
                # poses
                # --------------------------------------------------

                if os.path.exists(POSES_FILE):

                    mtime = os.path.getmtime(
                        POSES_FILE
                    )

                    if mtime > self._last_poses_mtime:

                        with open(
                            POSES_FILE,
                            'r',
                            encoding='utf-8'
                        ) as f:

                            self._cached_poses = json.load(f)

                        self._last_poses_mtime = mtime

                # --------------------------------------------------
                # actions
                # --------------------------------------------------

                if os.path.exists(ACTIONS_FILE):

                    mtime = os.path.getmtime(
                        ACTIONS_FILE
                    )

                    if mtime > self._last_actions_mtime:

                        with open(
                            ACTIONS_FILE,
                            'r',
                            encoding='utf-8'
                        ) as f:

                            self._cached_actions = json.load(f)

                        self._last_actions_mtime = mtime

                # --------------------------------------------------
                # sets
                # --------------------------------------------------

                if os.path.exists(SETS_FILE):

                    mtime = os.path.getmtime(
                        SETS_FILE
                    )

                    if mtime > self._last_sets_mtime:

                        with open(
                            SETS_FILE,
                            'r',
                            encoding='utf-8'
                        ) as f:

                            self._cached_sets = json.load(f)

                        self._last_sets_mtime = mtime

            except Exception as e:

                self.get_logger().error(
                    f"Error reading JSON files: {e}"
                )

        return (
            self._cached_sets,
            self._cached_actions,
            self._cached_poses
        )

    # ==============================================================
    # Unified action execution
    # ==============================================================

    def execute_action_by_index(
        self,
        index,
        goal_handle,
        source=None,
        cancel_event=None
    ):
        """
        所有 Robot Action 的統一執行入口。

        注意：

        ROS Action：
            _goal_callback() 已經設定 _is_executing=True

        Timeout / Listen：
            呼叫此函式前也會先設定 _is_executing=True
        """

        try:

            return self._execute_action_by_index_impl(
                index=index,
                goal_handle=goal_handle,
                source=source,
                cancel_event=cancel_event
            )

        except Exception as e:

            self.get_logger().error(
                f"execute_action_by_index 發生例外: {e}"
            )

            result = Fibonacci.Result()
            result.sequence = [0]

            if goal_handle is not None:

                try:
                    goal_handle.abort()
                except Exception:
                    pass

            return result

        finally:

            # ======================================================
            # 任務結束
            # ======================================================

            with self._lock:

                self._is_executing = False
                self._current_task_source = None

                self.trajectoring = False

            self.get_logger().info(
                f"任務結束: {source}"
            )

            # ======================================================
            # 如果有等待中的 Listen
            #
            # 現在是最佳執行時間
            # ======================================================

            self._start_pending_listen()

    # ==============================================================
    # Actual action execution
    # ==============================================================

    def _execute_action_by_index_impl(
        self,
        index,
        goal_handle,
        source=None,
        cancel_event=None
    ):

        sets, actions, poses = (
            self.load_actions_and_poses()
        )

        set_names = list(sets.keys())

        result = Fibonacci.Result()

        # ==========================================================
        # index check
        # ==========================================================

        if index < 0 or index >= len(set_names):

            self.get_logger().error(
                f"Set 索引超出了範圍: {index}"
            )

            result.sequence = [0]

            if goal_handle is not None:

                try:
                    goal_handle.abort()
                except Exception:
                    pass

            return result

        set_name = set_names[index]

        action_candidates = sets.get(
            set_name,
            []
        )

        if not action_candidates:

            self.get_logger().error(
                f"Set '{set_name}' 沒有任何 Action。"
            )

            result.sequence = [0]

            if goal_handle is not None:

                try:
                    goal_handle.abort()
                except Exception:
                    pass

            return result

        action_name = random.choice(
            action_candidates
        )

        self.get_logger().info(
            f"觸發動作 '{action_name}' "
            f"(Set索引: {index})"
        )

        # 依名稱播放機器人舞曲庫中已發佈的版本；內容由控制器檢查
        if action_name not in actions:

            self.get_logger().warn(
                f"動作 '{action_name}' 不存在。"
            )

            result.sequence = [0]

            if goal_handle is not None:

                try:
                    goal_handle.abort()
                except Exception:
                    pass

            return result

        choreo = self.ros_context.choreo_manager

        # ==========================================================
        # Execution variables
        # ==========================================================

        attempt = 0
        success = False
        canceled = False

        # ==========================================================
        # Retry loop
        # ==========================================================

        while True:

            if not rclpy.ok():
                break

            # ======================================================
            # Listen 優先中斷 Timeout
            # ======================================================

            if (
                cancel_event is not None
                and cancel_event.is_set()
            ):

                self.get_logger().warn(
                    f"動作 '{action_name}' "
                    "收到優先任務中斷要求。"
                )

                canceled = True

                try:

                    choreo.stop()

                except Exception as e:

                    self.get_logger().error(
                        f"停止軌跡失敗: {e}"
                    )

                break

            # ======================================================
            # ROS Action Cancel
            # ======================================================

            if goal_handle is not None:

                if goal_handle.is_cancel_requested:

                    canceled = True

                    try:

                        choreo.stop()

                    except Exception:
                        pass

                    break

            attempt += 1

            # ======================================================
            # Trajectory started
            # ======================================================

            self.trajectoring = True

            self._on_trajectory_started(
                action_name,
                attempt,
                source
            )

            # ======================================================
            # Play choreo
            # ======================================================

            playback = choreo.play(
                name=action_name,
                history=(
                    action_name,
                    source or "ROS 2 Server"
                )
            )

            # ======================================================
            # Wait for trajectory
            # ======================================================

            timeout_limit = 60.0

            elapsed = 0.0

            finished = False

            while elapsed < timeout_limit:

                # --------------------------------------------------
                # Listen priority
                # --------------------------------------------------

                if (
                    cancel_event is not None
                    and cancel_event.is_set()
                ):

                    self.get_logger().warn(
                        "Listen 優先任務要求停止 "
                        "Timeout 軌跡。"
                    )

                    canceled = True

                    try:

                        choreo.stop()

                    except Exception as e:

                        self.get_logger().error(
                            f"停止 Timeout 軌跡失敗: {e}"
                        )

                    break

                # --------------------------------------------------
                # Normal execution finished
                # --------------------------------------------------

                if playback.done.wait(
                    timeout=0.1
                ):

                    finished = True

                    break

                # --------------------------------------------------
                # ROS Action cancel
                # --------------------------------------------------

                if goal_handle is not None:

                    if goal_handle.is_cancel_requested:

                        canceled = True

                        try:
                            choreo.stop()
                        except Exception:
                            pass

                        break

                elapsed += 0.1

            # ======================================================
            # Trajectory ended
            # ======================================================

            self.trajectoring = False

            self._on_trajectory_ended(
                action_name,
                (
                    playback.success
                    if finished
                    else False
                ),
                canceled,
                source
            )

            # ======================================================
            # Cancelled
            # ======================================================

            if canceled:

                break

            # ======================================================
            # Success
            # ======================================================

            if (
                finished
                and playback.success
            ):

                success = True

                self.get_logger().info(
                    f"動作 '{action_name}' 順利完成。"
                )

                break

            # ======================================================
            # Failure / timeout
            # ======================================================

            self.get_logger().error(
                f"動作 '{action_name}' "
                "執行失敗或超時。"
            )

            # ======================================================
            # Retry disabled
            # ======================================================

            if not self.retry_on_failure:

                break

            # ======================================================
            # Retry limit
            # ======================================================

            if attempt >= self.max_retry_count:

                self.get_logger().error(
                    f"動作 '{action_name}' "
                    f"已達重試上限 "
                    f"({self.max_retry_count} 次)，"
                    "進行掛起。"
                )

                with self._lock:
                    self._suspended = True

                alert_msg = (
                    f"Action '{action_name}' "
                    f"failed after "
                    f"{self.max_retry_count} attempts.\n\n"

                    f"動作「{action_name}」"
                    f"已連續執行 "
                    f"{self.max_retry_count} 次失敗。\n\n"

                    "Action Server will resume "
                    "accepting goals after you "
                    "close this dialog.\n"

                    "關閉此視窗後，"
                    "Action Server 將恢復接收請求。"
                )

                self.alert_triggered.emit(
                    alert_msg
                )

                with self._lock:
                    self._suspended = False

                self.get_logger().info(
                    "警告視窗已關閉，"
                    "恢復 Action Server 接收。"
                )

                break

            # ======================================================
            # Retry
            # ======================================================

            self.get_logger().info(
                f"重試動作 '{action_name}' "
                f"(第 {attempt}/"
                f"{self.max_retry_count} 次)..."
            )

            # 不使用長時間 sleep，
            # 每 0.1 秒檢查 Listen priority
            retry_wait = 0.0

            while retry_wait < 1.0:

                if (
                    cancel_event is not None
                    and cancel_event.is_set()
                ):

                    canceled = True

                    break

                time.sleep(0.1)

                retry_wait += 0.1

            if canceled:
                break

        # ==========================================================
        # Final result
        # ==========================================================

        if canceled:

            self.get_logger().warn(
                f"動作 '{action_name}' "
                "已被取消 / 優先任務中斷。"
            )

            result.sequence = [0]

            if goal_handle is not None:

                try:
                    goal_handle.canceled()
                except Exception:
                    pass

            return result

        if success:

            result.sequence = [1]

            if goal_handle is not None:

                try:
                    goal_handle.succeed()
                except Exception:
                    pass

            return result

        result.sequence = [0]

        if goal_handle is not None:

            try:
                goal_handle.abort()
            except Exception:
                pass

        return result

    # ==============================================================
    # ROS Action callbacks
    # ==============================================================

    def execute_wave_hand(
        self,
        goal_handle
    ):

        self.get_logger().info(
            "收到 Wave Hand 目標。"
        )

        return self.execute_action_by_index(
            0,
            goal_handle,
            source="ROS 2 (/gui_wave_hand)"
        )

    def execute_chating(
        self,
        goal_handle
    ):

        self.get_logger().info(
            "收到 Chatting 目標。"
        )

        return self.execute_action_by_index(
            1,
            goal_handle,
            source="ROS 2 (/gui_chating)"
        )

    def execute_standby(
        self,
        goal_handle
    ):

        self.get_logger().info(
            "收到 Standby 目標。"
        )

        return self.execute_action_by_index(
            2,
            goal_handle,
            source="ROS 2 (/gui_standby)"
        )

    def execute_business_card(
        self,
        goal_handle
    ):

        self.get_logger().info(
            "收到 Business Card 目標。"
        )

        return self.execute_action_by_index(
            3,
            goal_handle,
            source="ROS 2 (/gui_business_card)"
        )

    # ==============================================================
    # Play Set
    # ==============================================================

    def execute_play_set(
        self,
        goal_handle,
        idle_trig=-1,
        cancel_event=None,
        source="ROS 2 (/gui_play_set)"
    ):
       

        # ==========================================================
        # Determine order
        # ==========================================================

        if idle_trig != -1:

            order = idle_trig

        else:

            order = goal_handle.request.order

        if self.is_cheese:
            if order != 5:
                return self.execute_action_by_index(
                -3,
                goal_handle,
                source=source,
                cancel_event=cancel_event
                )

        # ==========================================================
        # 遞出名條
        #
        # 保留原本邏輯
        # ==========================================================

        if self.wait_for_catch:

            if order != 11:
                return self.execute_action_by_index(
                    -1,
                    goal_handle,
                    source=source,
                    cancel_event=cancel_event
                )

        

        # ==========================================================
        # 遞名條
        # ==========================================================

        if order == 3:

            self.get_logger().info(
                "偵測到遞名條動作"
            )

            self.wait_for_catch = True

        # ==========================================================
        # 拍照狀態
        # ==========================================================

        if order == 5:

            if self.is_cheese:

                self.is_cheese = False

            else:

                return self.execute_action_by_index(
                    -2,
                    goal_handle,
                    source=source,
                    cancel_event=cancel_event
                )

        # ==========================================================
        # 開始拍照
        # ==========================================================

        if order == 4:

            self.is_cheese = True

        self.get_logger().info(
            f"收到 Play Set 目標，"
            f"指定索引: {order}"
        )

        return self.execute_action_by_index(
            order,
            goal_handle,
            source=source,
            cancel_event=cancel_event
        )

    # ==============================================================
    # Timeout task
    # ==============================================================

    def trigger_timeout_action(
        self,
        order=1
    ):
        """
        由 SettingPage 的 timeout timer 呼叫。

        Timeout 是最低優先級。

        如果：

            Listen 正在等待
                -> 不執行

            Listen 正在執行
                -> 不執行

            ROS Action 正在執行
                -> 不執行

            Timeout 正在執行
                -> 不重複執行

            沒有任何任務
                -> 執行 Timeout
        """

        with self._lock:

            # ------------------------------------------------------
            # Listen priority
            # ------------------------------------------------------

            if (
                self._pending_listen
                or self._listen_running
            ):

                self.get_logger().info(
                    "Listen 優先任務存在，"
                    "忽略 Timeout。"
                )

                return False

            # ------------------------------------------------------
            # Another task running
            # ------------------------------------------------------

            if self._is_executing:

                self.get_logger().info(
                    f"目前已有任務 "
                    f"({self._current_task_source}) "
                    "正在執行，忽略 Timeout。"
                )

                return False

            # ------------------------------------------------------
            # Start Timeout
            # ------------------------------------------------------

            self._is_executing = True

            self._current_task_source = "Timeout"

            # 清除上一個 cancel
            self._timeout_cancel_event.clear()

            cancel_event = (
                self._timeout_cancel_event
            )

        self.get_logger().info(
            f"開始執行 Timeout 任務，"
            f"order={order}"
        )

        # ==========================================================
        # 使用獨立 thread
        # ==========================================================

        def worker():

            try:
                
                self.execute_play_set(
                    None,
                    idle_trig=order,
                    cancel_event=cancel_event,
                    source="Timeout"
                )

            except Exception as e:

                self.get_logger().error(
                    f"Timeout 任務執行失敗: {e}"
                )

            # execute_action_by_index()
            # 的 finally 會處理：
            #
            # _is_executing=False
            # _current_task_source=None
            # _start_pending_listen()

        threading.Thread(
            target=worker,
            name="timeout_action_worker",
            daemon=True
        ).start()

        return True

    # ==============================================================
    # Listen / finger state
    # ==============================================================

    def listener_callback(
        self,
        msg
    ):

        value = msg.data

        self.get_logger().info(
            f"Get value: {value}, "
            f"wait_for_catch={self.wait_for_catch}, "
            f"trajectoring={self.trajectoring}, "
            f"task={self._current_task_source}"
        )

        # ==========================================================
        # 保留原本條件：
        #
        # 只有 wait_for_catch 時才接受拉取訊號
        # ==========================================================

        if not self.wait_for_catch:

            return

        # 只有 value == 0 才觸發
        if value != 0:

            return

        self.get_logger().info(
            "已接收拉取訊號，"
            "Listen 任務取得最高優先權。"
        )

        # ==========================================================
        # Lock state
        # ==========================================================

        with self._lock:

            # ------------------------------------------------------
            # Listen 已經在等待 / 執行
            # ------------------------------------------------------

            if (
                self._pending_listen
                or self._listen_running
            ):

                self.get_logger().info(
                    "Listen 任務已存在，"
                    "忽略重複訊號。"
                )

                return

            # ------------------------------------------------------
            # 建立 pending Listen
            # ------------------------------------------------------

            self._pending_listen = True

            current_source = (
                self._current_task_source
            )

            # ------------------------------------------------------
            # Timeout 是最低優先級
            #
            # 直接要求 Timeout 停止
            # ------------------------------------------------------

            if current_source == "Timeout":

                self.get_logger().warn(
                    "目前為 Timeout 任務，"
                    "Listen 優先，"
                    "要求立即停止 Timeout。"
                )

                self._timeout_cancel_event.set()

                try:

                    self.ros_context.choreo_manager.stop()

                except Exception as e:

                    self.get_logger().error(
                        f"停止 Timeout 任務失敗: {e}"
                    )

        # ==========================================================
        # 不要在 ROS subscriber callback
        # 裡直接執行 Robot Action
        #
        # 避免 callback 被長時間阻塞
        # ==========================================================

        self._start_pending_listen()

    # ==============================================================
    # Start pending Listen
    # ==============================================================

    def _start_pending_listen(self):
        """
        如果目前沒有其他任務，
        執行等待中的 Listen。
        """

        with self._lock:

            # ------------------------------------------------------
            # 沒有 Listen
            # ------------------------------------------------------

            if not self._pending_listen:

                return

            # ------------------------------------------------------
            # Listen 已經在執行
            # ------------------------------------------------------

            if self._listen_running:

                return

            # ------------------------------------------------------
            # 目前還有其他 Action
            #
            # ROS Action：
            # 等它完成
            #
            # Timeout：
            # listener_callback 已經要求停止
            # ------------------------------------------------------

            if self._is_executing:

                self.get_logger().info(
                    f"Listen 等待目前任務完成："
                    f"{self._current_task_source}"
                )

                return

            # ------------------------------------------------------
            # 開始 Listen
            # ------------------------------------------------------

            self._pending_listen = False
            self._listen_running = True

            self._is_executing = True
            self._current_task_source = "Listen"

        self.get_logger().info(
            "開始執行 Listen 優先任務。"
        )

        # ==========================================================
        # Worker
        # ==========================================================

        def worker():

            try:
                if self.finger_trick_time == 0:
                    self.finger_trick_time +=1
                elif self.finger_trick_time == 1:
                    self.execute_action_by_index(
                        11,
                        None,
                        source="ROS 2 (/finger_state)"
                    )

                    self.get_logger().info(
                        "Listen 優先任務完成。"
                    )
                    self.finger_trick_time = 0

                    self.wait_for_catch = False

                # --------------------------------------------------
                # 原本邏輯：
                #
                # 拉取成功後結束 wait_for_catch
                # --------------------------------------------------

                

            except Exception as e:

                self.get_logger().error(
                    f"Listen 任務執行失敗: {e}"
                )

            finally:

                with self._lock:

                    self._listen_running = False

                    # execute_action_by_index()
                    # 本身已經將 _is_executing=False
                    #
                    # 這裡再保護一次

                    self._is_executing = False

                    if self._current_task_source == "Listen":

                        self._current_task_source = None

                # --------------------------------------------------
                # 如果執行期間又有新的 Listen
                # 再檢查一次
                # --------------------------------------------------

                self._start_pending_listen()

        threading.Thread(
            target=worker,
            name="listen_action_worker",
            daemon=True
        ).start()

    # ==============================================================
    # Trajectory callbacks
    # ==============================================================

    def _on_trajectory_started(
        self,
        action_name,
        attempt,
        source
    ):
        """
        軌跡開始。
        """

        self.trajectoring = True

        self.get_logger().info(
            f"Trajectory started: "
            f"{action_name}, "
            f"attempt={attempt}, "
            f"source={source}"
        )

    def _on_trajectory_ended(
        self,
        action_name,
        success,
        canceled,
        source
    ):
        """
        軌跡結束。
        """

        self.trajectoring = False

        self.get_logger().info(
            f"Trajectory ended: "
            f"{action_name}, "
            f"success={success}, "
            f"canceled={canceled}, "
            f"source={source}"
        )

    # ==============================================================
    # Destroy
    # ==============================================================

    def destroy_node(self):

        # ==========================================================
        # 嘗試停止目前 Timeout
        # ==========================================================

        self._timeout_cancel_event.set()

        # ==========================================================
        # Stop trajectory
        # ==========================================================

        try:

            self.ros_context.choreo_manager.stop()

        except Exception:
            pass

        # ==========================================================
        # Destroy Action Servers
        # ==========================================================

        for name, server in list(
            self._servers.items()
        ):

            try:
                server.destroy()
            except Exception:
                pass

        self._servers.clear()

        # ==========================================================
        # Destroy ROS node
        # ==========================================================

        super().destroy_node()

