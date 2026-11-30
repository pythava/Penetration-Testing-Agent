class Memory:
    def __init__(self):
        self.branches = {}
        self.counter = 0

    def add(self, branch, value):
        if branch not in self.branches:
            self.branches[branch] = {}
        self.branches[branch][self.counter] = value
        self.counter += 1
        return f"[add result] : {branch}에 {value}를 성공적으로 저장했습니다"

    def get(self, branch):
        return f"[get result] : {self.branches.get(branch, {})}"

    def get_all(self):
        return f"[get_all result] : {{branch: dict(values) for branch, values in self.branches.items()}}"

    def delete(self, item_id):
        for branch, values in self.branches.items():
            if item_id in values:
                del values[item_id]
                return f"{item_id} 값을 성공적으로 삭제했습니다"
        return f"{item_id}를 삭제하는데 문제가 발생했습니다"

main_mem = Memory()