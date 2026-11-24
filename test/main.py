import sys
import platform
import rclpy
import numpy as np
import pybullet as p
import pybullet_data
from std_msgs.msg import String
from PySide6.QtWidgets import QApplication, QWidget, QPushButton, QMessageBox, QVBoxLayout, QHBoxLayout, QLabel, QFileDialog, QDoubleSpinBox, QScrollArea
from PySide6.QtGui import QFont, QImage, QPixmap, QMouseEvent, QWheelEvent
from PySide6.QtCore import QTimer, Qt, QPoint

class PyBulletView(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(640, 480)
        self.setStyleSheet("background-color: black; color: white;")
        self.setAlignment(Qt.AlignCenter)
        self.setText("PyBullet 3D Area\nLoad a URDF to start")
        
        # 相機參數
        self.camera_dist = 2.0
        self.camera_yaw = 50.0
        self.camera_pitch = -35.0
        self.camera_target = [0.0, 0.0, 0.5]
        
        # 滑鼠追蹤
        self.last_pos = QPoint()
        
    def mousePressEvent(self, event: QMouseEvent):
        self.last_pos = event.position().toPoint()
        
    def mouseMoveEvent(self, event: QMouseEvent):
        current_pos = event.position().toPoint()
        delta = current_pos - self.last_pos
        self.last_pos = current_pos
        
        if event.buttons() & Qt.LeftButton:
            # 旋轉相機 (Yaw / Pitch)
            self.camera_yaw += delta.x() * 0.5
            self.camera_pitch += delta.y() * 0.5
            self.camera_pitch = max(-89.0, min(89.0, self.camera_pitch))
            
        elif event.buttons() & (Qt.RightButton | Qt.MiddleButton):
            # 平移相機 (Pan)
            yaw_rad = np.radians(self.camera_yaw)
            dx = delta.x() * 0.005 * self.camera_dist
            dy = delta.y() * 0.005 * self.camera_dist
            
            self.camera_target[0] -= dx * np.cos(yaw_rad) - dy * np.sin(yaw_rad)
            self.camera_target[1] -= dx * np.sin(yaw_rad) + dy * np.cos(yaw_rad)

    def wheelEvent(self, event: QWheelEvent):
        # 縮放相機 (Zoom)
        zoom_factor = 0.1
        if event.angleDelta().y() > 0:
            self.camera_dist -= zoom_factor * self.camera_dist
        else:
            self.camera_dist += zoom_factor * self.camera_dist
        self.camera_dist = max(0.1, self.camera_dist)

class MainWindow(QWidget):
    def __init__(self):
        super().__init__()

        # 設定視窗標題與大小
        self.setWindowTitle("PySide6 Simple Project")
        self.resize(800, 600) # 擴大視窗以容納 3D 顯示

        # 建立主要水平佈局
        main_layout = QHBoxLayout()
        
        # 建立左側控制面板垂直佈局
        control_layout = QVBoxLayout()
        
        # 建立按鈕
        self.button = QPushButton("Click Me!")
        self.button.clicked.connect(self.show_popup)
        control_layout.addWidget(self.button)
        
        # 建立 ROS 2 測試按鈕
        self.ros_button = QPushButton("Start rclpy Publish")
        self.ros_button.clicked.connect(self.toggle_publish)
        control_layout.addWidget(self.ros_button)
        
        # 新增 Load URDF 按鈕
        self.urdf_button = QPushButton("Load URDF")
        self.urdf_button.clicked.connect(self.load_urdf)
        control_layout.addWidget(self.urdf_button)
        
        # Z 軸高度控制
        z_layout = QHBoxLayout()
        z_label = QLabel("Z Offset:")
        self.z_spinbox = QDoubleSpinBox()
        self.z_spinbox.setRange(-10.0, 10.0)
        self.z_spinbox.setSingleStep(0.1)
        self.z_spinbox.setValue(0.0)
        self.z_spinbox.valueChanged.connect(self.update_z_offset)
        z_layout.addWidget(z_label)
        z_layout.addWidget(self.z_spinbox)
        control_layout.addLayout(z_layout)
        
        # 關節控制的 ScrollArea
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.joints_widget = QWidget()
        self.joints_layout = QVBoxLayout(self.joints_widget)
        self.joints_layout.addStretch() # 預設推到最上
        self.scroll_area.setWidget(self.joints_widget)
        control_layout.addWidget(self.scroll_area)
        
        self.robotId = None
        
        # 建立右側 PyBullet 顯示區域 (PyBulletView)
        self.image_label = PyBulletView()
        
        # 將左右區域加入主佈局
        main_layout.addLayout(control_layout, 1) # 比例 1
        main_layout.addWidget(self.image_label, 3) # 比例 3
        
        # 設定視窗的主要佈局
        self.setLayout(main_layout)

        # ====== PyBullet 初始化 ======
        self.physicsClient = p.connect(p.DIRECT)
        p.setAdditionalSearchPath(pybullet_data.getDataPath())
        # 不設定重力，以免模型掉落
        
        # 建立 Timer 用於持續更新 PyBullet 影像
        self.render_timer = QTimer(self)
        self.render_timer.timeout.connect(self.update_pybullet_render)
        self.render_timer.start(30) # 約 30 FPS

        # 初始化 ROS 2 節點與發布者
        self.ros_node = rclpy.create_node('pyside6_test_node')
        self.ros_publisher = self.ros_node.create_publisher(String, 'test_topic', 10)
        self.publish_count = 0

        # 建立 QTimer 用於連續發送
        self.publish_timer = QTimer(self)
        self.publish_timer.timeout.connect(self.publish_ros_message)
        self.is_publishing = False

    def update_z_offset(self, value):
        if self.robotId is not None:
            pos, orn = p.getBasePositionAndOrientation(self.robotId)
            p.resetBasePositionAndOrientation(self.robotId, [pos[0], pos[1], value], orn)

    def update_joint_state(self, joint_index, value):
        if self.robotId is not None:
            p.resetJointState(self.robotId, joint_index, value)

    def clear_joint_ui(self):
        # 移除 joints_layout 內的所有元件
        while self.joints_layout.count() > 1: # 留下最後一個 stretch
            item = self.joints_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                # 若是子 layout 也需要清除
                while item.layout().count():
                    subitem = item.layout().takeAt(0)
                    if subitem.widget():
                        subitem.widget().deleteLater()

    def build_joint_ui(self):
        self.clear_joint_ui()
        if self.robotId is None:
            return
            
        num_joints = p.getNumJoints(self.robotId)
        for j in range(num_joints):
            info = p.getJointInfo(self.robotId, j)
            joint_name = info[1].decode('utf-8')
            joint_type = info[2]
            
            # 只為可動關節建立 UI (Revolute: 0, Prismatic: 1)
            if joint_type in [p.JOINT_REVOLUTE, p.JOINT_PRISMATIC]:
                lower_limit = info[8]
                upper_limit = info[9]
                
                # 假如沒有設 limit 或 limit 寫錯，給一個預設的寬鬆範圍
                if lower_limit >= upper_limit:
                    lower_limit = -3.14159
                    upper_limit = 3.14159
                    
                layout = QHBoxLayout()
                label = QLabel(joint_name)
                
                spinbox = QDoubleSpinBox()
                spinbox.setRange(lower_limit, upper_limit)
                spinbox.setSingleStep(0.05)
                spinbox.setValue((lower_limit + upper_limit) / 2.0)
                
                # 這裡需要利用 lambda 的預設參數來綁定特定的 joint_index
                spinbox.valueChanged.connect(lambda val, j_idx=j: self.update_joint_state(j_idx, val))
                
                layout.addWidget(label)
                layout.addWidget(spinbox)
                
                # 建立一個 widget 來裝這個 layout，然後加進 scroll area
                row_widget = QWidget()
                row_widget.setLayout(layout)
                self.joints_layout.insertWidget(self.joints_layout.count() - 1, row_widget)
                
                # 初始化到中心點
                p.resetJointState(self.robotId, j, spinbox.value())

    def load_urdf(self):
        # 打開檔案選擇視窗
        file_name, _ = QFileDialog.getOpenFileName(self, "Open URDF", "", "URDF Files (*.urdf);;All Files (*)")
        if file_name:
            p.resetSimulation()
            self.robotId = None
            self.clear_joint_ui()
            # 嘗試載入基礎地面
            try:
                plane_id = p.loadURDF("plane.urdf")

                p.changeVisualShape(
                    plane_id,
                    -1,
                    textureUniqueId=p.loadTexture("/home/jin/controller_UI/grid.png")
                )

            except Exception:
                pass
                
            current_z = self.z_spinbox.value()
            startPos = [0, 0, current_z]
            startOrientation = p.getQuaternionFromEuler([0, 0, 0])
            try:
                # 使用 useFixedBase=True 讓模型固定在原點不被物理引擎干擾
                self.robotId = p.loadURDF(file_name, startPos, startOrientation, useFixedBase=True)
                
                # 關閉所有碰撞 (Base + Joints) 以免有內部自撞或與地面碰撞抖動
                p.setCollisionFilterGroupMask(self.robotId, -1, 0, 0)
                for j in range(p.getNumJoints(self.robotId)):
                    p.setCollisionFilterGroupMask(self.robotId, j, 0, 0)
                    
                print(f"Loaded URDF: {file_name}")
                self.build_joint_ui()
            except p.error as e:
                QMessageBox.critical(self, "Error", f"Failed to load URDF:\n{str(e)}")

    def update_pybullet_render(self):
        # 執行一步物理模擬
        p.stepSimulation()
        
        # 取得相機影像
        width = self.image_label.width() # 640
        height = self.image_label.height() # 480
        viewMatrix = p.computeViewMatrixFromYawPitchRoll(
            cameraTargetPosition=self.image_label.camera_target,
            distance=self.image_label.camera_dist,
            yaw=self.image_label.camera_yaw,
            pitch=self.image_label.camera_pitch,
            roll=0,
            upAxisIndex=2) # PyBullet 預設 Z 向上
        projectionMatrix = p.computeProjectionMatrixFOV(
            fov=60.0,
            aspect=1.0,
            nearVal=0.1,
            farVal=100.1)
            
        width, height, rgbImg, depthImg, segImg = p.getCameraImage(
            width=width, 
            height=height,
            viewMatrix=viewMatrix,
            projectionMatrix=projectionMatrix,
            shadow=0,               # <--- 加入這一行，0 表示關閉陰影
            renderer=p.ER_BULLET_HARDWARE_OPENGL # 或者使用 ER_BULLET_HARDWARE_OPENGL
        )
            
        # 轉換 rgbImg 到 numpy array
        img_np = np.reshape(rgbImg, (height, width, 4)).astype(np.uint8)
        
        # 將 numpy array 轉為 QImage 並顯示
        qimg = QImage(img_np.data, width, height, width * 4, QImage.Format_RGBA8888)
        self.image_label.setPixmap(QPixmap.fromImage(qimg))

    def show_popup(self):
        # 建立彈出視窗
        msg_box = QMessageBox()
        msg_box.setWindowTitle("System Info")
        system_info = f"System Name: {platform.system()} {platform.release()}"
        msg_box.setText(system_info)
        # 顯示彈出視窗
        msg_box.exec()

    def toggle_publish(self):
        if self.is_publishing:
            self.publish_timer.stop()
            self.ros_button.setText("Start rclpy Publish")
            self.is_publishing = False
            print("Stopped publishing.")
        else:
            self.publish_timer.start(1000) # 每 1000 毫秒 (1秒) 發送一次
            self.ros_button.setText("Stop rclpy Publish")
            self.is_publishing = True
            print("Started publishing.")

    def publish_ros_message(self):
        # 發送 ROS 2 訊息
        msg = String()
        self.publish_count += 1
        msg.data = f"Hello ROS 2 from PySide6! Count: {self.publish_count}"
        self.ros_publisher.publish(msg)
        print(f"Published to test_topic: {msg.data}")

if __name__ == "__main__":
    # 初始化 ROS 2
    rclpy.init(args=sys.argv)

    # 初始化應用程式
    app = QApplication(sys.argv)
    
    # 設定預設字體以解決中文顯示問題 (通常 Linux 適用 Noto Sans 或 Ubuntu 等)
    font = QFont()
    font.setFamily("sans-serif")  # 使用系統預設的無襯線字體，通常能更好地 fallback 到中文字體
    font.setPointSize(11)
    app.setFont(font)
    
    # 建立主視窗並顯示
    window = MainWindow()
    window.show()
    
    # 進入應用程式的主迴圈
    exit_code = app.exec()
    
    # 清理 ROS 2 資源
    window.ros_node.destroy_node()
    rclpy.shutdown()
    
    # 清理 PyBullet
    p.disconnect()
    
    sys.exit(exit_code)
