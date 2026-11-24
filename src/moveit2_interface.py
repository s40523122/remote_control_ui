import rclpy
from moveit.planning import MoveItPy
from geometry_msgs.msg import PoseStamped


class MoveItController:

    def __init__(self, node_name="moveit_controller", planning_group="arm"):
        rclpy.init()

        self.moveit = MoveItPy(node_name=node_name)
        self.group = self.moveit.get_planning_component(planning_group)

        self.planning_group = planning_group

    # =========================
    # 🔥 核心：用時間控制速度
    # =========================
    def _set_motion_time(self, seconds: float):
        """
        MoveIt 沒有直接 set time，
        用 velocity scaling 反推時間概念
        """

        if seconds <= 0:
            return

        # 粗略 mapping（可自行調整）
        # 越小 → 越慢
        scaling = min(1.0, 1.0 / seconds)

        self.group.set_max_velocity_scaling_factor(scaling)
        self.group.set_max_acceleration_scaling_factor(scaling)

    # =========================
    # 1️⃣ Joint control + time
    # =========================
    def go_to_joint_state(self, joint_dict, time_sec=None):

        if time_sec:
            self._set_motion_time(time_sec)

        self.group.set_goal_state(joint_positions=joint_dict)

        plan = self.group.plan()

        if plan:
            self.moveit.execute(plan.trajectory)
            return True

        return False

    # =========================
    # 2️⃣ TCP / Pose + time
    # =========================
    def go_to_pose(self, pose: PoseStamped, time_sec=None):

        if time_sec:
            self._set_motion_time(time_sec)

        self.group.set_goal_state(pose_stamped_msg=pose)

        plan = self.group.plan()

        if plan:
            self.moveit.execute(plan.trajectory)
            return True

        return False

    # =========================
    # 3️⃣ Named state + time
    # =========================
    def go_to_named_state(self, name: str, time_sec=None):

        if time_sec:
            self._set_motion_time(time_sec)

        self.group.set_goal_state(configuration_name=name)

        plan = self.group.plan()

        if plan:
            self.moveit.execute(plan.trajectory)
            return True

        return False

    def shutdown(self):
        rclpy.shutdown()