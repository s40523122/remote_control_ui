# Robot GUI 系統設計規格

## 1. 目標

建立一個 PySide6 機器人控制 GUI 系統，需滿足以下條件：

- UI 只負責顯示與輸入
- 業務邏輯與 UI 完全分離
- UI 不可直接操作 ROS 或 robot
- 未來可將 Mock robot 替換為 ROS2，不需修改 UI 或業務邏輯
- 架構簡單、可維護、易 debug

---

## 2. 架構

```text
UI
↓
Controller（唯一入口）
↓
Service（業務邏輯）
↓
Robot Adapter（Mock / ROS2）
↓
State Store
↓
UI 更新
```

---

## 3. 模組說明

### 3.1 UI（PySide6）

職責：
- 顯示 robot state
- 接收使用者輸入（slider、button）
- 呼叫 controller

限制：
- 不可包含業務邏輯
- 不可直接呼叫 robot
- 不可直接使用 ROS
- 不持有 state

---

### 3.2 Controller

職責：
- 接收 UI 輸入
- 呼叫 service 處理邏輯
- 呼叫 robot adapter 發送指令
- 更新 state store

規則：
- UI 只能呼叫 controller
- 所有流程集中在 controller

---

### 3.3 Service（業務邏輯）

職責：
- joint limit 檢查
- 值範圍限制
- 業務規則處理

限制：
- 不依賴 UI
- 不依賴 ROS
- 不處理顯示或輸入

---

### 3.4 Robot Adapter

介面：

```python
class RobotAdapter:
    def send_joint(name: str, value: float):
        pass
```

實作：

- MockRobot（開發階段）
- ROS2Robot（未來替換）

限制：
- 不可依賴 UI
- 不可包含業務邏輯

---

### 3.5 State Store

職責：
- 儲存 robot state
- 提供 UI 訂閱更新

規則：
- 唯一 state source
- UI 只讀取 state store

---

## 4. 資料流程

### UI → Robot

```text
UI event
→ Controller
→ Service
→ Robot Adapter
→ State Store
```

### Robot → UI

```text
Robot Adapter
→ State Store
→ UI 更新
```

---

## 5. Controller API

```python
class RobotController:

    def set_joint(name: str, value: float):
        pass

    def get_state():
        pass
```

---

## 6. Robot Adapter（Mock）

```python
class MockRobot:

    def send_joint(self, name, value):
        print(name, value)
```

---

## 7. Service 範例

```python
class RobotService:

    def set_joint(self, name, value):
        if value > 180:
            value = 180
        if value < -180:
            value = -180
        return name, value
```

---

## 8. State 格式

```python
state = {
    "R_SHOULDER_P": 0.0,
    "R_ELBOW_Y": 0.0
}
```

---

## 9. UI 規則

UI 只能：

- 顯示 state
- 接收 input
- 呼叫 controller

範例流程：

```text
slider change → controller.set_joint()
state change → UI update
```

---

## 10. 禁止事項

UI 不可：
- 呼叫 robot
- 包含業務邏輯
- 管理 state

Service 不可：
- 依賴 UI
- 使用 PySide6

Controller 不可：
- 分散業務邏輯
- 變成 event system

---

## 11. 專案結構

```text
project/
  main.py

  ui/
    main_window.py

  controller/
    robot_controller.py

  domain/
    robot_service.py

  infrastructure/
    mock_robot.py
    ros_robot.py

  state/
    state_store.py
```

---

## 12. 可替換性

將來替換 ROS2 時：

- 只替換 Robot Adapter
- UI 不變
- Controller 不變
- Service 不變