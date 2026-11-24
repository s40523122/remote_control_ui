import threading
import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from moveit_msgs.action import ExecuteTrajectory
from moveit_msgs.msg import RobotTrajectory
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
from builtin_interfaces.msg import Duration
from std_msgs.msg import String


class TrajectoryExecutionManager(Node):
    """
    Trajectory Execution Action Client Node for planning and executing manual trajectories.
    """

    def __init__(self, robot_info_manager, action_logger):
        super().__init__('trajectory_execution_manager')
        self.robot_info_manager = robot_info_manager
        self.action_logger = action_logger
        
        self.log_callback = None
        self.joint_names = []
        self.points = []
        
        self.current_action_name = None
        self.current_action_source = None
        
        self.execution_done_event = threading.Event()
        self.execution_success = False
        
        self.dependencies = []  # 用來儲存每個點對應的自定義字串標籤
        self.triggered_points = set()   # 用來追蹤哪些點的字串已經發布過了，避免重複發布

        self.event_pub = self.create_publisher(String, 'joint_events', 10)      # 建立事件通知的 Publisher

        # 【優化】建立一個 ROS 2 定時器，每 0.02 秒 (50Hz) 執行一次檢查
        # 初始狀態下不開機 (timer.cancel())
        self.check_timer = self.create_timer(0.02, self.check_joint_arrival)
        self.check_timer.cancel()

        # 建立 ExecuteTrajectory Action Client
        self._action_client = ActionClient(self, ExecuteTrajectory, 'execute_trajectory')
        self.get_logger().info('等待 execute_trajectory Action 伺服器...')
        self._action_client.wait_for_server()
        self.get_logger().info('execute_trajectory Action 伺服器就緒')

    def clear_points(self):
        """清除所有軌跡點"""
        self.points.clear()
        self.dependencies.clear()
        self.triggered_points.clear()
        self.get_logger().info("已清除軌跡點 (Cleared trajectory points)")

    def set_joint_names(self, joint_names):
        """設定軌跡控制的關節名稱"""
        self.joint_names = list(joint_names)
        self.get_logger().info(f"設定關節名稱: {self.joint_names}")

    def add_point(self, positions, time_from_start_sec, dependence="-"):
        """
        新增一個 JointTrajectoryPoint 到點清單
        """
        point = JointTrajectoryPoint()
        point.positions = [float(p) for p in positions]
        
        # 轉換秒數為 builtin_interfaces.msg.Duration
        sec = int(time_from_start_sec)
        nanosec = int((time_from_start_sec - sec) * 1e9)
        
        duration = Duration()
        duration.sec = sec
        duration.nanosec = nanosec
        point.time_from_start = duration
        
        self.points.append(point)
        self.dependencies.append(dependence)
        self.get_logger().info(f"已新增軌跡點: 位置={positions}, 時間={time_from_start_sec}s, 關聯標籤={dependence}")

    def execute(self, action_name=None, source=None, log_callback=None):
        """
        執行構建好的軌跡，並發送到 action 伺服器
        """
        self.execution_done_event.clear()
        self.execution_success = False
        
        self.current_action_name = action_name
        self.current_action_source = source

        if log_callback:
            self.log_callback = log_callback

        if not self.joint_names:
            msg = "錯誤：尚未設定關節名稱，無法執行軌跡。"
            self.get_logger().error(msg)
            if self.log_callback:
                self.log_callback(msg, "#ff4444")
            if self.current_action_name:
                self.action_logger.log_instant(self.current_action_name, self.current_action_source, "Failed (No joint names)")
            return

        if not self.points:
            msg = "錯誤：無新增軌跡點，無法執行軌跡。"
            self.get_logger().error(msg)
            if self.log_callback:
                self.log_callback(msg, "#ff4444")
            if self.current_action_name:
                self.action_logger.log_instant(self.current_action_name, self.current_action_source, "Failed (No points)")
            return

        # 每次執行前，重置觸發狀態追蹤
        self.triggered_points.clear()

        # Log start
        if self.current_action_name:
            self.action_logger.log_start(self.current_action_name, self.current_action_source)

        # 1. 建立 JointTrajectory
        joint_trajectory = JointTrajectory()
        joint_trajectory.joint_names = self.joint_names
        joint_trajectory.points = self.points
        joint_trajectory.header.stamp = self.get_clock().now().to_msg()
        joint_trajectory.header.frame_id = 'base_link'

        # 2. 建立 RobotTrajectory
        robot_trajectory = RobotTrajectory()
        robot_trajectory.joint_trajectory = joint_trajectory

        # 3. 建立 Action Goal
        goal_msg = ExecuteTrajectory.Goal()
        goal_msg.trajectory = robot_trajectory

        msg = f"正在發送軌跡執行請求，共有 {len(self.points)} 個點..."
        self.get_logger().info(msg)
        if self.log_callback:
            self.log_callback(msg, "#00aaff")

        # 4. 發送 Action 請求
        self._send_goal_future = self._action_client.send_goal_async(
            goal_msg,
            feedback_callback=self.feedback_callback
        )
        self._send_goal_future.add_done_callback(self.goal_response_callback)

    def feedback_callback(self, feedback_msg):
        feedback = feedback_msg.feedback

        msg = f"軌跡執行狀態: {feedback.state}"
        self.get_logger().info(msg)
        if self.log_callback:
            self.log_callback(msg, "#ffff00")

    def goal_response_callback(self, future):
        goal_handle = future.result()
        if not goal_handle.accepted:
            msg = "軌跡目標被拒絕 (Trajectory Goal Rejected)"
            self.get_logger().info(msg)
            if self.log_callback:
                self.log_callback(msg, "#ff4444")
            self.execution_success = False
            
            if self.current_action_name:
                self.action_logger.log_end(self.current_action_name, self.current_action_source, "Rejected")
                
            self.execution_done_event.set()
            return
        
        # 開啟 ROS 原生定時器
        self.triggered_points.clear()
        self.check_timer.reset() # 啟動定時器

        msg = "軌跡目標已接受，開始執行 (Trajectory Goal Accepted! Executing...)"
        self.get_logger().info(msg)
        if self.log_callback:
            self.log_callback(msg, "#ffff00")

        self._get_result_future = goal_handle.get_result_async()
        self._get_result_future.add_done_callback(self.get_result_callback)

    def get_result_callback(self, future):
        self.check_timer.cancel() # 關閉 ROS 原生定時器

        result = future.result().result
        error_val = result.error_code.val
        status_msg = f"軌跡執行完成！錯誤代碼: {error_val}"
        self.get_logger().info(status_msg)

        # 1 通常代表 SUCCESS (與 MoveGroupManager 一致)
        color = "#00ffaa" if error_val == 1 else "#ff4444"
        if self.log_callback:
            self.log_callback(status_msg, color)

        self.execution_success = (error_val == 1)
        
        if self.current_action_name:
            result_str = "Success" if self.execution_success else f"Failed (Error: {error_val})"
            self.action_logger.log_end(self.current_action_name, self.current_action_source, result_str)
            
        self.execution_done_event.set()

    def check_joint_arrival(self):
        """
        [ROS 定時器驅動] 獨立的主動抽查邏輯
        """
        # 透過公開的 API get_all_joints() 獲取資料，不依賴任何 Qt 訊號
        current_joints = self.robot_info_manager.get_all_joints()
        if not current_joints:
            return

        TOLERANCE = 0.03 
        for idx, point in enumerate(self.points):
            if idx in self.triggered_points or not self.dependencies[idx]:
                continue
            
            all_joints_reached = True
            for j_idx, j_name in enumerate(self.joint_names):
                if j_name in current_joints:
                    if abs(current_joints[j_name] - point.positions[j_idx]) > TOLERANCE:
                        all_joints_reached = False
                        break
                else:
                    all_joints_reached = False
                    break
            
            if all_joints_reached:
                msg = String(data=self.dependencies[idx])
                self.event_pub.publish(msg)
                self.triggered_points.add(idx)
