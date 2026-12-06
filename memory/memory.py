import copy
import threading
import requests

SERVER_MEMORY_API = "http://127.0.0.1:5000/api/memory"


class Memory:
    def __init__(self, scope="main", goal_id=None, persona_name=None):
        self.scope = scope
        self.goal_id = goal_id
        self.persona_name = persona_name
        self.branches = {}
        self.counter = 0
        self._lock = threading.Lock()

    def sync(self):
        with self._lock:
            branches_snapshot = copy.deepcopy(self.branches)
        if self.scope == "main":
            payload = {"main": branches_snapshot}
        else:
            payload = {"sub": {str(self.goal_id): {self.persona_name: branches_snapshot}}}
        try:
            requests.post(SERVER_MEMORY_API, json=payload, timeout=3)
        except requests.RequestException:
            pass

    def add(self, branch, value):
        with self._lock:
            if branch not in self.branches:
                self.branches[branch] = {}
            self.branches[branch][self.counter] = value
            self.counter += 1
        self.sync()
        return f"[add result] : {branch}에 {value}를 성공적으로 저장했습니다"

    def get(self, branch):
        with self._lock:
            return f"[get result] : {self.branches.get(branch, {})}"

    def get_all(self):
        with self._lock:
            return f"[get_all result] : {self.branches}"

    def delete(self, item_id):
        with self._lock:
            found = False
            for branch, values in self.branches.items():
                if item_id in values:
                    del values[item_id]
                    found = True
                    break
        if found:
            self.sync()
            return f"{item_id} 값을 성공적으로 삭제했습니다"
        return f"{item_id}를 삭제하는데 문제가 발생했습니다"


main_mem = Memory(scope="main")