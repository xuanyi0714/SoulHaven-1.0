"""工具实现模块。

当前包含：
- generate_event：登记后台世界事件任务，临时通知后继续角色回复。
- search_topics：薄入口，复用 world 选题规划和 memory 的受限 ID 检索，结果仅用于本轮。
- get_current_time_tool：获取当前真实时间。
- get_weather_tool：查询指定城市当前天气。
- recall_digest / recall_original：摘要优先的历史回忆，候选临时筛选后保留。
- web_search：DeepSeek、IQS、Tavily、Exa、Kimi 及自定义网页搜索、抓取与编号筛选。
- search_providers：独立搜索服务的 HTTP 协议适配；不负责模型调用与聊天调度。

具体工具类放在本目录；工具对象的集合入口在
backend.use_tools.get_tools 中。后续新增工具时，两处都需要更新。
本目录与 backend.llms、backend.memory、backend.use_tools 同级。
"""
