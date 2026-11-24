import rclpy
from rclpy.node import Node

from tf2_ros import Buffer, TransformListener, TransformException
from rclpy.duration import Duration
from rclpy.time import Time


class TfExampleNode(Node):

    def __init__(self):
        super().__init__("tf_example_node")

        # TF buffer + listener
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)

        # 每 0.5 秒查一次 TF
        self.timer = self.create_timer(0.5, self.timer_callback)

        self.get_logger().info("TF node started")

    def timer_callback(self):

        parent_frame = "R_SHOULDER_P_S"
        child_frame = "R_WRIST_R_S"

        try:
            # 直接抓最新 TF
            transform = self.tf_buffer.lookup_transform(
                parent_frame,
                child_frame,
                Time()
            )

            x = transform.transform.translation.x
            y = transform.transform.translation.y
            z = transform.transform.translation.z

            self.get_logger().info(
                f"TF OK: x={x:.3f}, y={y:.3f}, z={z:.3f}"
            )

        except TransformException as ex:
            self.get_logger().warn(f"TF fail: {ex}")


def main(args=None):

    rclpy.init(args=args)

    node = TfExampleNode()
    
    rclpy.spin(node)

    

    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()