import os
import json
import threading
from datetime import datetime
from PySide6.QtCore import QObject, Signal

class ActionLogger(QObject):
    # Qt Signal to notify the UI thread that a log has changed (added or updated)
    log_updated = Signal()

    def __init__(self):
        super().__init__()
        self.history_file = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "action_history.json"
        )
        self.lock = threading.Lock()
        self.logs = []
        self._load_logs()

    def _load_logs(self):
        with self.lock:
            if os.path.exists(self.history_file):
                try:
                    with open(self.history_file, 'r', encoding='utf-8') as f:
                        self.logs = json.load(f)
                    
                    # Clean up any lingering "Executing" states from previous runs
                    changed = False
                    for entry in self.logs:
                        if entry.get("result") == "Executing":
                            entry["result"] = "Interrupted"
                            changed = True
                    if changed:
                        self._save_logs()
                except Exception as e:
                    print(f"[ActionLogger] Error loading history: {e}")
                    self.logs = []
            else:
                self.logs = []

    def _save_logs(self):
        try:
            with open(self.history_file, 'w', encoding='utf-8') as f:
                json.dump(self.logs, f, indent=4, ensure_ascii=False)
        except Exception as e:
            print(f"[ActionLogger] Error saving history: {e}")

    def log_start(self, action_name, source):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.lock:
            entry = {
                "id": len(self.logs) + 1,
                "timestamp": timestamp,
                "action_name": action_name,
                "source": source,
                "result": "Executing"
            }
            self.logs.append(entry)
            self._save_logs()
        self.log_updated.emit()
        return entry["id"]

    def log_end(self, action_name, source, result):
        with self.lock:
            updated = False
            # Find the last "Executing" entry with matching name and source to update
            for entry in reversed(self.logs):
                if entry["action_name"] == action_name and entry["source"] == source and entry["result"] == "Executing":
                    entry["result"] = result
                    updated = True
                    break
            if not updated:
                # If not found, log it as a new entry
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                entry = {
                    "id": len(self.logs) + 1,
                    "timestamp": timestamp,
                    "action_name": action_name,
                    "source": source,
                    "result": result
                }
                self.logs.append(entry)
            self._save_logs()
        self.log_updated.emit()

    def log_instant(self, action_name, source, result):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.lock:
            entry = {
                "id": len(self.logs) + 1,
                "timestamp": timestamp,
                "action_name": action_name,
                "source": source,
                "result": result
            }
            self.logs.append(entry)
            self._save_logs()
        self.log_updated.emit()

    def get_logs(self):
        with self.lock:
            return list(self.logs)

    def clear_logs(self):
        with self.lock:
            self.logs = []
            self._save_logs()
        self.log_updated.emit()
