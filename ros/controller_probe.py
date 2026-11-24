"""Controller Probe – 非阻塞地偵測 switch_group_controller 是否就緒。

UI 啟動時尚未建立 RosContext（其 ChoreoManager 會阻塞等待 server），
因此用一個獨立 rclpy Context 的輕量 node，以 QTimer 輪詢 action server 是否出現。
server_is_ready() 只查詢 ROS graph，不需要 spin，所以可以直接在 GUI 執行緒呼叫。
"""
import rclpy
from rclpy.action import ActionClient
from PySide6.QtCore import QObject, QTimer, Signal

from graphen_interfaces.action import PlayChoreo


class ControllerProbe(QObject):

    ready = Signal()

    def __init__(self, action_name, poll_interval_ms=500, parent=None):
        super().__init__(parent)
        self.action_name = action_name

        self._context = None
        self._node = None
        self._client = None

        self._timer = QTimer(self)
        self._timer.setInterval(poll_interval_ms)
        self._timer.timeout.connect(self._poll)

    @property
    def running(self):
        return self._timer.isActive()

    def start(self):
        if self.running:
            return
        # 使用獨立 Context，避免與之後 RosContext 的 rclpy.init() 衝突
        self._context = rclpy.Context()
        rclpy.init(context=self._context)
        self._node = rclpy.create_node('controller_probe', context=self._context)
        self._client = ActionClient(self._node, PlayChoreo, self.action_name)
        self._node.get_logger().info(f"Waiting for controller '{self.action_name}'...")
        self._timer.start()

    def stop(self):
        self._timer.stop()
        if self._client is not None:
            self._client.destroy()
            self._client = None
        if self._node is not None:
            self._node.destroy_node()
            self._node = None
        if self._context is not None:
            self._context.try_shutdown()
            self._context = None

    def _poll(self):
        if self._client is None or not self._client.server_is_ready():
            return
        self._node.get_logger().info(f"Controller '{self.action_name}' is available")
        # 先釋放 probe 資源再通知，讓接收端可以安全地建立 RosContext
        self.stop()
        self.ready.emit()
