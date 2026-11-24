import os
import json
from rclpy.node import Node
from rclpy.action import ActionServer
from rclpy.action.server import GoalResponse
from example_interfaces.action import Fibonacci
from PySide6.QtCore import QObject, Signal

POSES_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "poses.json")
ACTIONS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "actions.json")
SETTINGS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "settings.json")

class ActionServerManager(Node, QObject):
    """
    ROS 2 Node that runs 5 Action Servers:
    - /gui_wave_hand (triggers index 0 action)
    - /gui_chating (triggers index 1 action)
    - /gui_standby (triggers index 2 action)
    - /gui_business_card (triggers index 3 action)
    - /gui_play_set (triggers custom action index specified by goal parameter 'order')
    """

    # Signal emitted (from ROS thread) to trigger popup on the UI thread
    # Argument: alert message string
    alert_triggered = Signal(str)

    def __init__(self, ros_context):
        Node.__init__(self, 'action_server_manager')
        QObject.__init__(self)
        self.ros_context = ros_context
        
        # Flag: when True, new incoming goals are rejected until alert is dismissed
        self._suspended = False
        
        # Dictionary of action servers
        self._servers = {}
        
        # 1. /gui_wave_hand
        self._servers['wave_hand'] = ActionServer(
            self,
            Fibonacci,
            'gui_wave_hand',
            execute_callback=self.execute_wave_hand,
            goal_callback=self._goal_callback,
        )
        
        # 2. /gui_chating
        self._servers['chating'] = ActionServer(
            self,
            Fibonacci,
            'gui_chating',
            execute_callback=self.execute_chating,
            goal_callback=self._goal_callback,
        )
        
        # 3. /gui_standby
        self._servers['standby'] = ActionServer(
            self,
            Fibonacci,
            'gui_standby',
            execute_callback=self.execute_standby,
            goal_callback=self._goal_callback,
        )
        
        # 4. /gui_business_card
        self._servers['business_card'] = ActionServer(
            self,
            Fibonacci,
            'gui_business_card',
            execute_callback=self.execute_business_card,
            goal_callback=self._goal_callback,
        )
        
        # 5. /gui_play_set
        self._servers['play_set'] = ActionServer(
            self,
            Fibonacci,
            'gui_play_set',
            execute_callback=self.execute_play_set,
            goal_callback=self._goal_callback,
        )
        
        self.retry_on_failure = False
        self.max_retry_count = 3
        self.load_settings()
        
        self.get_logger().info("Action Server Manager initialized with 5 action servers.")

    # ── Goal acceptance / rejection ────────────────────────────────────────────
    
    def _goal_callback(self, goal_request):
        """Reject all new goals while suspended (alert popup is showing)."""
        if self._suspended:
            self.get_logger().warn("Action Server is suspended (retry limit reached). Rejecting new goal.")
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    # ── Settings persistence ────────────────────────────────────────────────────

    def load_settings(self):
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.retry_on_failure = data.get("retry_on_failure", False)
                    self.max_retry_count = data.get("max_retry_count", 3)
            except Exception as e:
                self.get_logger().error(f"Error loading settings: {e}")

    def save_settings(self):
        try:
            data = {
                "retry_on_failure": self.retry_on_failure,
                "max_retry_count": self.max_retry_count,
            }
            with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            self.get_logger().error(f"Error saving settings: {e}")

    def set_retry_on_failure(self, enabled: bool):
        self.retry_on_failure = enabled
        self.save_settings()

    def set_max_retry_count(self, count: int):
        self.max_retry_count = max(1, count)
        self.save_settings()

    # ── Actions / poses loading ────────────────────────────────────────────────

    def load_actions_and_poses(self):
        """Loads actions and poses definitions from json files dynamically."""
        poses = {}
        actions = {}
        if os.path.exists(POSES_FILE):
            try:
                with open(POSES_FILE, 'r', encoding='utf-8') as f:
                    poses = json.load(f)
            except Exception as e:
                self.get_logger().error(f"Error loading poses: {e}")
                
        if os.path.exists(ACTIONS_FILE):
            try:
                with open(ACTIONS_FILE, 'r', encoding='utf-8') as f:
                    actions = json.load(f)
            except Exception as e:
                self.get_logger().error(f"Error loading actions: {e}")
        return actions, poses

    # ── Core execution ─────────────────────────────────────────────────────────

    def execute_action_by_index(self, index, goal_handle, source=None):
        """Builds and executes the trajectory sequence for the action at the specified index."""
        actions, poses = self.load_actions_and_poses()
        action_names = list(actions.keys())
        
        result = Fibonacci.Result()
        
        if index < 0 or index >= len(action_names):
            self.get_logger().error(f"Action index out of range: {index}. Available actions: {len(action_names)}")
            result.sequence = [0] # 0 indicates failure
            goal_handle.succeed()
            return result
            
        action_name = action_names[index]
        self.get_logger().info(f"Triggering action '{action_name}' at index {index}")
        
        sequence = actions.get(action_name, [])
        if not sequence:
            self.get_logger().warn(f"Action '{action_name}' has no poses/steps in sequence.")
            result.sequence = [0]
            goal_handle.succeed()
            return result
            
        # Collect all joint names present in the sequence
        joint_names_set = []
        for step in sequence:
            pose_name = step.get("pose")
            pose_data = poses.get(pose_name, {})
            for group, joints in pose_data.items():
                for joint in joints.keys():
                    if joint not in joint_names_set:
                        joint_names_set.append(joint)
                        
        if not joint_names_set:
            self.get_logger().warn(f"Action '{action_name}' poses contain no joint values.")
            result.sequence = [0]
            goal_handle.succeed()
            return result
        
        # Retry counter
        attempt = 0
            
        while True:
            # Check if rclpy is still ok
            import rclpy
            if not rclpy.ok():
                break

            # Get current joint positions from RobotInfoManager
            all_joints_current = self.ros_context.robot_info_manager.get_all_joints()
            current_positions = []
            for name in joint_names_set:
                val = all_joints_current.get(name, 0.0)
                current_positions.append(val)
                
            # Access and configure trajectory manager
            traj_manager = self.ros_context.trajectory_execution_manager
            traj_manager.clear_points()
            traj_manager.set_joint_names(joint_names_set)
            
            # Add start point: current pose at time 0.0s
            traj_manager.add_point(current_positions, 0.0, "-")
            
            # Add consecutive steps from the sequence
            current_time = 0.0
            last_positions = list(current_positions)
            
            for step in sequence:
                pose_name = step.get("pose")
                dep = step.get("dep", "-")
                try:
                    duration = float(step.get("time", 3.0))
                except ValueError:
                    duration = 3.0
                    
                pose_data = poses.get(pose_name, {})
                
                step_positions = []
                for j_idx, name in enumerate(joint_names_set):
                    found = False
                    for group, joints in pose_data.items():
                        if name in joints:
                            step_positions.append(joints[name])
                            found = True
                            break
                    if not found:
                        step_positions.append(last_positions[j_idx])
                        
                current_time += duration
                traj_manager.add_point(step_positions, current_time, dep)
                last_positions = step_positions
                
            # Server logger callback during execution
            def server_log(msg, color="#ffffff"):
                self.get_logger().info(f"[Server Execution: {action_name}] {msg}")
                
            # Execute the trajectory
            attempt += 1
            traj_manager.execute(action_name=action_name, source=source or "ROS 2 Server", log_callback=server_log)
            
            # Block and wait for execution completion (maximum timeout of 60 seconds)
            finished = traj_manager.execution_done_event.wait(timeout=60.0)
            if finished and traj_manager.execution_success:
                self.get_logger().info(f"Action '{action_name}' executed successfully.")
                result.sequence = [1] # 1 indicates success
                break
            else:
                self.get_logger().error(f"Action '{action_name}' execution failed or timed out.")
                result.sequence = [0] # 0 indicates failure
                
                if self.retry_on_failure:
                    # Check if max retry limit is reached
                    if attempt >= self.max_retry_count:
                        self.get_logger().error(
                            f"Action '{action_name}' reached max retry limit ({self.max_retry_count}). "
                            "Suspending action server and notifying user."
                        )
                        # Suspend new goals and show alert dialog (blocks until user closes it)
                        self._suspended = True
                        alert_msg = (
                            f"Action '{action_name}' failed after {self.max_retry_count} attempts.\n\n"
                            f"動作「{action_name}」已連續執行 {self.max_retry_count} 次失敗。\n\n"
                            "Action Server will resume accepting goals after you close this dialog.\n"
                            "關閉此視窗後，Action Server 將恢復接收請求。"
                        )
                        # Emit signal to main UI thread (BlockingQueuedConnection waits for dialog to close)
                        self.alert_triggered.emit(alert_msg)
                        # Execution reaches here only after the dialog is dismissed
                        self._suspended = False
                        self.get_logger().info("Alert dismissed. Action Server resumed.")
                        break
                    else:
                        self.get_logger().info(
                            f"Retrying action '{action_name}' execution (attempt {attempt}/{self.max_retry_count})..."
                        )
                        import time
                        time.sleep(1.0)
                        continue
                else:
                    break
            
        goal_handle.succeed()
        return result

    def execute_wave_hand(self, goal_handle):
        self.get_logger().info("Received Wave Hand goal.")
        return self.execute_action_by_index(0, goal_handle, source="ROS 2 (/gui_wave_hand)")
        
    def execute_chating(self, goal_handle):
        self.get_logger().info("Received Chatting goal.")
        return self.execute_action_by_index(1, goal_handle, source="ROS 2 (/gui_chating)")
        
    def execute_standby(self, goal_handle):
        self.get_logger().info("Received Standby goal.")
        return self.execute_action_by_index(2, goal_handle, source="ROS 2 (/gui_standby)")
        
    def execute_business_card(self, goal_handle):
        self.get_logger().info("Received Business Card goal.")
        return self.execute_action_by_index(3, goal_handle, source="ROS 2 (/gui_business_card)")
        
    def execute_play_set(self, goal_handle):
        order = goal_handle.request.order
        self.get_logger().info(f"Received Play Set goal with action index: {order}")
        return self.execute_action_by_index(order, goal_handle, source="ROS 2 (/gui_play_set)")

    def destroy_node(self):
        """Cleanup all action server objects and destroy the node."""
        for name, server in list(self._servers.items()):
            server.destroy()
        super().destroy_node()
