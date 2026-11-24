import threading

import rclpy

from rclpy.executors import MultiThreadedExecutor

from ros.action_logger import ActionLogger
from ros.robot_info_manager import RobotInfoManager
from ros.tf_manager import TFManager
from ros.action_server_manager import ActionServerManager
from ros.choreo_manager import ChoreoManager
from ros.arm_ik_client import ArmIkClient


class RosContext:

    def __init__(self):

        rclpy.init()

        self.executor = MultiThreadedExecutor()

        self.action_logger = ActionLogger()

        self.robot_info_manager = RobotInfoManager()

        self.tf_manager = TFManager()

        self.choreo_manager = ChoreoManager(action_logger=self.action_logger)

        self.arm_ik_client = ArmIkClient()

        self.action_server_manager = ActionServerManager(self)

        self.executor.add_node(self.robot_info_manager)
        self.executor.add_node(self.tf_manager)
        self.executor.add_node(self.robot_info_manager.parser)
        self.executor.add_node(self.choreo_manager)
        self.executor.add_node(self.arm_ik_client)
        self.executor.add_node(self.action_server_manager)

        self.thread = threading.Thread(
            target=self.executor.spin,
            daemon=True
        )

        self.thread.start()

    def get_logger(self):
        return self.robot_info_manager.get_logger()

    def get_all_groups(self):
        return self.robot_info_manager.get_all_groups()

    def get_group_joints_with_limits(self, group_name, use_degrees=False):
        return self.robot_info_manager.get_group_joints_with_limits(group_name, use_degrees=use_degrees)


    def shutdown(self):

        self.executor.shutdown()

        self.robot_info_manager.destroy_node()
        self.tf_manager.destroy_node()
        self.choreo_manager.destroy_node()
        self.arm_ik_client.destroy_node()
        self.action_server_manager.destroy_node()

        rclpy.shutdown()