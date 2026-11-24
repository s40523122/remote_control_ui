"""Arm IK Client – arm_ik_server 的 tcp_jog 服務客戶端。

tcp_jog 只負責「算出這一步的關節角」，不會移動手臂；實際播放交給 ChoreoManager。
"""
from rclpy.node import Node

from graphen_interfaces.srv import TcpJog

DEFAULT_TCP_JOG_SERVICE = '/arm_ik_server/tcp_jog'


class ArmIkClient(Node):

    def __init__(self, tcp_jog_service=DEFAULT_TCP_JOG_SERVICE):
        super().__init__('arm_ik_client')
        self.tcp_jog_service = tcp_jog_service
        self._tcp_jog_client = self.create_client(TcpJog, tcp_jog_service)

    def tcp_jog(self, arm, axis, delta, frame, reference, on_done):
        """
        計算末端單步後的關節角。

        Args:
            arm: 'right' / 'left'
            axis: 0 Tx、1 Ty、2 Tz、3 R、4 P、5 Y、6 E
            delta: Tx/Ty/Tz 為 m；R/P/Y/E 為 rad
            frame: 0 手腕座標、1 軀幹座標
            reference: 上一步的 positions；None 代表以目前角度為基準
            on_done: callback(success, message, positions, max_joint_delta, joint_names)，
                     在 ROS executor thread 中呼叫。joint_names 若回應沒有此欄位則為 None。
        """
        if not self._tcp_jog_client.service_is_ready():
            on_done(False, f"tcp_jog service '{self.tcp_jog_service}' is not available", [], 0.0, None)
            return

        request = TcpJog.Request()
        request.arm = arm
        request.axis = int(axis)
        request.delta = float(delta)
        request.frame = int(frame)
        request.reference = [float(v) for v in (reference or [])]

        def on_response(future):
            try:
                res = future.result()
            except Exception as e:
                on_done(False, f"tcp_jog error: {e}", [], 0.0, None)
                return
            # 說明文件寫「positions 順序同 joint_names」，回應若帶 joint_names 就以它為準
            joint_names = list(res.joint_names) if hasattr(res, 'joint_names') else None
            on_done(res.success, res.message, list(res.positions),
                    float(res.max_joint_delta), joint_names)

        self._tcp_jog_client.call_async(request).add_done_callback(on_response)
