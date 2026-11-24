from rclpy.node import Node

import tf2_ros


class TFManager(Node):

    def __init__(self):

        super().__init__('tf_manager')

        self.buffer = tf2_ros.Buffer()

        self.listener = tf2_ros.TransformListener(
            self.buffer,
            self
        )

    def lookup(self, target, source):

        try:

            return self.buffer.lookup_transform(
                target,
                source,
                rclpy.time.Time()
            )

        except Exception as e:

            self.get_logger().warning(str(e))

            return None