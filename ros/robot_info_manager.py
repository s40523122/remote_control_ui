from PySide6.QtCore import QObject, Signal

import rclpy
from rclpy.node import Node

from sensor_msgs.msg import JointState

from ros.robot_description_parser import RobotDescriptionParser
import tf2_ros

class RobotInfoManager(Node, QObject):

    joint_updated = Signal(dict)
    # 關節來源切換時通知 UI（True = 影子示教）
    shadow_teach_changed = Signal(bool)

    def __init__(self):

        super().__init__('robot_info_manager')
        QObject.__init__(self)

        # joint cache
        self.joints = {}
        self.joint_state = JointState()

        # 關節來源 topic 參數化，可用 --ros-args -p 覆寫
        self.declare_parameter('joint_states_topic', '/joint_states')
        self.declare_parameter('shadow_teach_topic', '/mujoco_viewer_teach/pose')
        self.joint_states_topic = self.get_parameter('joint_states_topic').value
        self.shadow_teach_topic = self.get_parameter('shadow_teach_topic').value
        self.declare_parameter('shadow_teach_set_topic', '/mujoco_viewer_teach/set_pose')
        self.shadow_teach_set_topic = self.get_parameter('shadow_teach_set_topic').value

        # 影子示教時 Control 頁的單步目標直接設定到 viewer，不經過控制器
        self._teach_set_pub = self.create_publisher(JointState, self.shadow_teach_set_topic, 10)

        # 影子示教模式：開啟時以示教 topic 取代 /joint_states 作為目前關節值
        self._shadow_teach = False

        # 兩個來源都常駐訂閱，於 callback 依模式過濾；
        # 避免在 UI 執行緒建立/銷毀 subscription 與 executor 執行緒競爭
        self.create_subscription(
            JointState,
            self.joint_states_topic,
            lambda msg: self._joint_cb(msg, from_teach=False),
            10
        )
        self.create_subscription(
            JointState,
            self.shadow_teach_topic,
            lambda msg: self._joint_cb(msg, from_teach=True),
            10
        )

        # TF
        self.tf_buffer = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(
            self.tf_buffer,
            self
        )

        # RobotDescriptionParser
        self.parser = RobotDescriptionParser()

    # -------- joint --------
    def _joint_cb(self, msg, from_teach):

        if from_teach != self._shadow_teach:
            return

        self.joint_state.name = list(msg.name)
        self.joint_state.position = list(msg.position)

        for name, pos in zip(msg.name, msg.position):
            self.joints[name] = pos

        self.joint_updated.emit(self.joints.copy())

    def set_shadow_teach(self, enabled: bool):
        """切換關節來源；清空快取以免新舊來源的值混用。"""
        enabled = bool(enabled)
        if enabled == self._shadow_teach:
            return
        self._shadow_teach = enabled
        self.joints = {}
        self.joint_state = JointState()
        self.get_logger().info(
            f"Joint source switched to {self.shadow_teach_topic if enabled else self.joint_states_topic}"
        )
        self.shadow_teach_changed.emit(enabled)

    def is_shadow_teach(self) -> bool:
        return self._shadow_teach

    def publish_teach_pose(self, positions: dict):
        """發布絕對關節角 {joint: rad} 到示教 viewer 的 set_pose（只帶要改的關節）。"""
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = list(positions.keys())
        msg.position = [float(v) for v in positions.values()]
        self._teach_set_pub.publish(msg)

    def get_joint(self, name):

        return self.joints.get(name)

    def get_joint_state(self):

        return [self.joint_state.name, self.joint_state.position]

    def get_all_joints(self):

        return self.joints.copy()

    # -------- tf --------
    def lookup_tf(self, target, source):

        try:
            return self.tf_buffer.lookup_transform(
                target,
                source,
                rclpy.time.Time()
            )
        except Exception:
            return None

    # -------- robot description --------
    def get_all_groups(self):
        self.get_logger().info("正在獲取所有群組...")
        
        # 等待資料接收，最多等待 10 秒避免 UI 永久卡死
        import time
        start_time = time.time()
        while rclpy.ok() and (time.time() - start_time < 10.0):
            if self.parser.urdf_xml and self.parser.srdf_xml:
                groups = self.parser.get_all_groups()
                self.get_logger().info(f"成功獲取群組: {groups}")
                return groups
            
            # 不需要手動 spin_once，因為 parser 已經加入 RosContext 的 executor
            time.sleep(0.1)
            
        if not (self.parser.urdf_xml and self.parser.srdf_xml):
            self.get_logger().error("超時：未能接收到 /robot_description 或 /robot_description_semantic")
        else:
            self.get_logger().warn("已接收到描述文件，但未找到任何群組")
            
        return []

    def get_group_joints_with_limits(self, group_name, use_degrees=False):
        return self.parser.get_group_joints_with_limits(group_name, use_degrees=use_degrees)


        