"""按需查询角色共用的用户详细认识。"""

from backend.memory.user_knowledge import query_user_knowledge


class RecallUserTool:
    name = "recall_user"

    def call(self, character, question):
        return query_user_knowledge(character, question)
