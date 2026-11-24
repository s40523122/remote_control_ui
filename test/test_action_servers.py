import sys
import os
import time
import threading
import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient, ActionServer
from rclpy.executors import MultiThreadedExecutor
from example_interfaces.action import Fibonacci

# Add parent directory to path so we can import from 'ros'
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ros.action_server_manager import ActionServerManager

class MockRobotInfoManager:
    def get_all_joints(self):
        return {
            "joint1": 0.5,
            "joint2": -0.2,
            "joint3": 0.0
        }

class MockPlayback:
    def __init__(self):
        self.done = threading.Event()
        self.success = False
        self.message = ''


class MockChoreoManager:
    def play(self, name=None, content=None, *, history=None, on_done=None, **kwargs):
        pb = MockPlayback()

        # 模擬非同步播放，0.5 s 後回報成功
        def run_mock():
            time.sleep(0.5)
            pb.success = True
            pb.message = 'Finished'
            pb.done.set()
            if on_done:
                on_done(True, pb.message)

        threading.Thread(target=run_mock, daemon=True).start()
        return pb

    def stop(self):
        pass

class MockRosContext:
    def __init__(self):
        self.robot_info_manager = MockRobotInfoManager()
        self.choreo_manager = MockChoreoManager()

class TestActionClient(Node):
    def __init__(self):
        super().__init__('test_action_client')
        self._wave_hand_client = ActionClient(self, Fibonacci, 'gui_wave_hand')
        self._play_set_client = ActionClient(self, Fibonacci, 'gui_play_set')

    def send_wave_hand_goal(self):
        self.get_logger().info("Waiting for /gui_wave_hand server...")
        self._wave_hand_client.wait_for_server()
        
        goal_msg = Fibonacci.Goal()
        goal_msg.order = 0
        
        self.get_logger().info("Sending wave_hand goal...")
        send_goal_future = self._wave_hand_client.send_goal_async(goal_msg)
        rclpy.spin_until_future_complete(self, send_goal_future)
        
        goal_handle = send_goal_future.result()
        if not goal_handle.accepted:
            self.get_logger().error("Goal rejected")
            return None
            
        self.get_logger().info("Goal accepted, waiting for result...")
        get_result_future = goal_handle.get_result_async()
        rclpy.spin_until_future_complete(self, get_result_future)
        return get_result_future.result().result

    def send_play_set_goal(self, index):
        self.get_logger().info("Waiting for /gui_play_set server...")
        self._play_set_client.wait_for_server()
        
        goal_msg = Fibonacci.Goal()
        goal_msg.order = index
        
        self.get_logger().info(f"Sending play_set goal with index {index}...")
        send_goal_future = self._play_set_client.send_goal_async(goal_msg)
        rclpy.spin_until_future_complete(self, send_goal_future)
        
        goal_handle = send_goal_future.result()
        if not goal_handle.accepted:
            self.get_logger().error("Goal rejected")
            return None
            
        self.get_logger().info("Goal accepted, waiting for result...")
        get_result_future = goal_handle.get_result_async()
        rclpy.spin_until_future_complete(self, get_result_future)
        return get_result_future.result().result

def main():
    print("Initializing rclpy...")
    rclpy.init()

    # Create Mock RosContext
    mock_context = MockRosContext()

    # Create ActionServerManager using mock context
    print("Starting ActionServerManager...")
    action_manager = ActionServerManager(mock_context)

    # Use a MultiThreadedExecutor to spin the ActionServerManager in background
    executor = MultiThreadedExecutor()
    executor.add_node(action_manager)
    
    executor_thread = threading.Thread(target=executor.spin, daemon=True)
    executor_thread.start()
    print("ActionServerManager background spinner thread started.")

    # Create client node
    client = TestActionClient()

    try:
        # Test 1: Test wave_hand action server
        print("\n=== Test 1: Testing /gui_wave_hand action server ===")
        res1 = client.send_wave_hand_goal()
        if res1 is not None:
            print(f"Test 1 result: sequence = {res1.sequence}")
            assert list(res1.sequence) == [1], f"Expected [1], got {res1.sequence}"
            print("Test 1 SUCCESS!")
        else:
            print("Test 1 FAILED (goal rejected)")

        # Test 2: Test play_set action server with valid index 0
        print("\n=== Test 2: Testing /gui_play_set with valid index 0 ===")
        res2 = client.send_play_set_goal(0)
        if res2 is not None:
            print(f"Test 2 result: sequence = {res2.sequence}")
            assert list(res2.sequence) == [1], f"Expected [1], got {res2.sequence}"
            print("Test 2 SUCCESS!")
        else:
            print("Test 2 FAILED (goal rejected)")

        # Test 3: Test play_set action server with invalid index 999
        print("\n=== Test 3: Testing /gui_play_set with invalid index 999 ===")
        res3 = client.send_play_set_goal(999)
        if res3 is not None:
            print(f"Test 3 result: sequence = {res3.sequence}")
            assert list(res3.sequence) == [0], f"Expected [0], got {res3.sequence}"
            print("Test 3 SUCCESS!")
        else:
            print("Test 3 FAILED (goal rejected)")

    finally:
        print("\nCleaning up...")
        client.destroy_node()
        action_manager.destroy_node()
        executor.shutdown()
        rclpy.shutdown()
        print("rclpy cleanup complete. Test run completed.")

if __name__ == "__main__":
    main()
