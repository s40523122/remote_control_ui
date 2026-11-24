import rclpy
from rclpy.node import Node

from sensor_msgs.msg import JointState


class JointListener(Node):

    def __init__(self):
        super().__init__('joint_listener')

        self.joint_positions = {}

        self.listeners = []

        self.subscription = self.create_subscription(
            JointState,
            '/joint_states',
            self.joint_callback,
            10
        )

    def add_listener(self, callback):
        self.listeners.append(callback)

    def joint_callback(self, msg):

        for name, pos in zip(msg.name, msg.position):
            self.joint_positions[name] = pos

        # 通知所有訂閱者
        for callback in self.listeners:
            callback(self.joint_positions)


if __name__ == '__main__':

    rclpy.init()

    node = JointListener()

    rclpy.spin(node)

    node.destroy_node()
    rclpy.shutdown()
    
