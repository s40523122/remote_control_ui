import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy, DurabilityPolicy
from std_msgs.msg import String
import copy
import xml.etree.ElementTree as ET
import math

class RobotDescriptionParser(Node):
    def __init__(self):
        super().__init__('robot_description_parser')

        # 儲存原始字串
        self.urdf_xml = None
        self.srdf_xml = None
        # 關節極限快取 {(group, use_degrees): result}：每次查詢都重新解析整份 URDF/SRDF，
        # 在 Orin 上切換 group 時有感；收到新的描述檔時整個換掉（executor 執行緒中單一賦值即可）
        self._limits_cache = {}
        
        qos_profile = QoSProfile(
            reliability=ReliabilityPolicy.RELIABLE,
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            durability=DurabilityPolicy.TRANSIENT_LOCAL  # 關鍵：必須設定為 Transient Local
        )

        self.sub_urdf = self.create_subscription(
            String, '/robot_description', self.urdf_callback, qos_profile)
        self.sub_srdf = self.create_subscription(
            String, '/robot_description_semantic', self.srdf_callback, qos_profile)

        # 訂閱話題
        # self.sub_urdf = self.create_subscription(
        #     String, '/robot_description', self.urdf_callback, 10)
        # self.sub_srdf = self.create_subscription(
        #     String, '/robot_description_semantic', self.srdf_callback, 10)

        self.get_logger().info("等待 /robot_description 與 /robot_description_semantic...")

    def urdf_callback(self, msg):
        self.urdf_xml = msg.data
        self._limits_cache = {}
        self.get_logger().info("已接收到 URDF")

    def srdf_callback(self, msg):
        self.srdf_xml = msg.data
        self._limits_cache = {}
        self.get_logger().info("已接收到 SRDF")

    def get_all_groups(self):
        """返回所有群組名稱列表"""
        if not self.srdf_xml:
            return []
        
        root = ET.fromstring(self.srdf_xml)
        groups = [group.get('name') for group in root.findall('group')]
        return groups

    def get_group_joints_with_limits(self, group_name, use_degrees=False):
        """
        返回指定群組的關節名稱及其對應的左右極限 [lower, upper]

        結果會快取；回傳副本，呼叫端修改不會污染快取。
        """
        if not self.urdf_xml or not self.srdf_xml:
            self.get_logger().warn("URDF 或 SRDF 尚未就緒")
            return {}

        # 先取得目前快取的參考，避免與 callback 換掉快取時交錯
        cache = self._limits_cache
        key = (group_name, use_degrees)
        if key not in cache:
            result = self._parse_group_joints_with_limits(group_name, use_degrees)
            # 找不到群組時不快取，描述檔更新後可再查
            if not result:
                return result
            cache[key] = result
        return copy.deepcopy(cache[key])

    def _parse_group_joints_with_limits(self, group_name, use_degrees):

        srdf_root = ET.fromstring(self.srdf_xml)
        urdf_root = ET.fromstring(self.urdf_xml)

        # 1. 在 SRDF 中找到目標 Group
        target_group = None
        for group in srdf_root.findall('group'):
            if group.get('name') == group_name:
                target_group = group
                break

        if target_group is None:
            self.get_logger().error(f"找不到群組: {group_name}")
            return {}

        # 2. 獲取該群組內的所有關節名稱
        joint_names = [j.get('name') for j in target_group.findall('joint')]

        # 3. 從 URDF 中提取這些關節的 limit
        result = {}
        for joint_node in urdf_root.findall('joint'):
            name = joint_node.get('name')
            if name in joint_names:
                limit = joint_node.find('limit')
                if limit is not None:
                    lower = float(limit.get('lower', 0.0))
                    upper = float(limit.get('upper', 0.0))

                    if use_degrees:
                        lower = math.degrees(lower)
                        upper = math.degrees(upper)

                    result[name] = {"lower": round(lower, 1), "upper": round(upper, 1)}
                else:
                    result[name] = {"lower": "fixed", "upper": "fixed"}

        return result

def main(args=None):
    rclpy.init(args=args)
    node = RobotDescriptionParser()

    # 簡單測試迴圈：等待資料接收後執行一次查詢
    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=1.0)
            if node.urdf_xml and node.srdf_xml:
                # 範例功能呼叫
                groups = node.get_all_groups()
                node.get_logger().info(f"所有群組: {groups}")

                if groups:
                    test_group = groups[0]
                    limits = node.get_group_joints_with_limits(test_group, True)
                    node.get_logger().info(f"群組 '{test_group}' 的關節極限: {limits}")
                
                break # 測試完成後退出
    except KeyboardInterrupt:
        pass

    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()