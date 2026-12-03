"""世界级逻辑：管理世界设定、单人世界事件和异步话题选择。

世界观向量的构建与检索仍由 backend.memory.world 负责。
事件工具适配在 backend.tools，后台生成及本轮完成信号在本目录管理。
topic_generator 仅在内置现实世界自动调度；topic_planner 为主动/自动入口共用
只读会话快照和一次 skip/extend/open 规划，先查世界再按目录检索，不写历史。
topic_library/ 存放公共话题汇总稿、专题、演绎指南与验收记录，由 backend.memory 编译素材。
"""
