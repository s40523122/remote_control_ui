from PySide6.QtCore import QThread, Signal
import rclpy

class ROS2Thread(QThread):
    def __init__(self, node):
        super().__init__()
        self.node = node

    def run(self):
        # 在子執行緒中開始 spin
        rclpy.spin(self.node)

    def stop(self):
        # 停止 spin 並關閉節點
        self.node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()