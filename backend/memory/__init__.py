"""管理对话历史、角色记忆库及公共话题库。

topic_sources/topic_taxonomy/topic_mappings 负责素材快照编译、词表和审阅映射；
topic_index 负责版本目录、增量嵌入、发布/回退和按合格 ID 的只读检索；
topic_library 保留显式 CLI，聊天不会补建数据库或集合。
世界与会话的选题规划由 backend.world.topic_planner 承接。
"""
