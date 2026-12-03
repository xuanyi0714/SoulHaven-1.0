"""模型结构化输出格式定义。

作用：
1. 使用 Pydantic 的 BaseModel 和 Field 定义 ResponseFormat；
2. 使用 JsonOutputParser 生成 JSON 输出格式说明并解析模型输出。

该模块不依赖 Character 或具体工具，避免和 backend.llms.llms_main 形成循环导入。
"""

from datetime import datetime, timedelta, timezone
from typing import Any
from typing import Literal, get_args

from langchain_core.output_parsers import JsonOutputParser
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from backend.character.feelings import FeelingKind, FEELING_GUIDANCE


CHANNEL_PHONE = "up"
CHANNEL_FACE = "down"
VALID_CHANNELS = frozenset({CHANNEL_PHONE, CHANNEL_FACE})
DISTANCE_NEAR = "near"
DISTANCE_FAR = "far"
VALID_DISTANCES = frozenset({DISTANCE_NEAR, DISTANCE_FAR})
BEIJING_TIMEZONE = timezone(timedelta(hours=8))


def now_beijing() -> datetime:
    """集中获取当前 UTC+8 时间，便于测试固定时钟。"""
    return datetime.now(BEIJING_TIMEZONE)

OFFLINE_REPLY_STYLE = """【当面回复的格式（channel="down"）】
当面对话（channel="down"）的 content 默认只写一个紧凑、连续的自然段，不主动插入换行或空行，不采用“先说一段、空一行、再补一段点评”的写法。旧历史、对话示例或说话风格中的多段写法，不作为本轮排版范例。
content 必须是角色实际说出的内容，不得用候选编号数组、轮次编号或其他协议字段的值代替正文。
用简短的中文圆括号（动作、神态或语气）与角色直接说的话紧接着交错书写；当面普通回复至少有一处贴合当前场景的自然表现。括号外直接写台词，不给整段台词套引号，不另起一段写旁白，不写“她说”“角色回答道”等小说式叙述。
括号内只描述角色自己当下能表现出来的动作或神态，不写隐藏心声、好感度数值、模型推理或用户尚未做出的行为。不为凑动作凭空增加道具，不每句话都加动作，不反复套用同一个动作开头；措辞与反应仍按角色的性格和实际情绪决定。
例如：（把杯子放到一旁，抬眼看你）先坐会儿，今天的事慢慢说。
例如：（脸色沉下来，拎起背包）你这是干什么呀？（转身走开）我现在不想和你说话。
示例仅说明动作与台词如何连在一段里，不能照搬场景、道具或情绪。
若用户本轮明确要求纯台词、多段、列表、诗歌、代码等其他形式，则遵循用户指定形式，可以按需换行。本规则只约束当面回复的可见 content，不约束思考字段、独立心声、记忆摘要或用户输入。"""

ONLINE_REPLY_STYLE = """【手机回复的格式（channel="up"）】
当你选择通过手机发消息（channel="up"）时，content 只写会真正发送出去的短信/聊天文字，口吻自然贴合发信息的方式。
不要在 content 中写括号舞台动作、神态或旁白（例如不要写“（低头揉手腕）好”“（叹了口气）没事”）。
正常语义括号附注（如“带两本书（数学和英语）”“周三（下周）见面”）、颜文字、代码以及用户要求的其他格式都可正常保留。
此时身体动作若有需要可写进 hidden_action（也可填“无”）；手机回复中的 hidden_action 永远不会被用户观察到或播报，后续也不能假定用户看见过该动作。"""

ROLEPLAY_REPLY_STYLE = OFFLINE_REPLY_STYLE + "\n\n" + ONLINE_REPLY_STYLE

REPLY_STYLE_REMINDER = (
    "若本次给出最终回复，当面回复（channel=\"down\"）的 content 用一个连续段落，"
    "括号动作与台词紧接着写，不主动换行或空行；手机回复（channel=\"up\"）只写发出的聊天文字，"
    "不写括号舞台动作。用户本轮明确指定其他形式时按其要求。仅筛选资料而不回复时仍遵循当前筛选要求。"
)
OFFLINE_REPLY_STYLE_REMINDER = (
    "若本次给出最终回复，channel 填 \"down\"，content 用一个连续段落，"
    "括号动作与台词紧接着写，不主动换行或空行；用户本轮明确指定其他形式时按其要求。"
)
ONLINE_REPLY_STYLE_REMINDER = (
    "若本次给出最终回复，channel 填 \"up\"，content 只写手机上会发出去的真实聊天文字，"
    "不要把动作或神态写进括号里；正常语义括注、颜文字、代码和用户指定格式可正常保留。"
)


def reply_style_reminder_for(allowed_channels: tuple[str, ...] | frozenset[str] = VALID_CHANNELS) -> str:
    allowed = frozenset(allowed_channels)
    if allowed == {CHANNEL_PHONE}:
        return ONLINE_REPLY_STYLE_REMINDER
    if allowed == {CHANNEL_FACE}:
        return OFFLINE_REPLY_STYLE_REMINDER
    return REPLY_STYLE_REMINDER

HIDDEN_ACTION_GUIDANCE = (
    "hidden_action 是角色自己当下细微、短暂、试图掩饰的动作或神态，例如眼角闪过一丝委屈、"
    "偷偷咽一下口水、笑意刚出现便压下去。只描述可被仔细观察的身体表现，不写内心独白、"
    "推理、数值、他人行动或新的情节。按人设和场景自然决定，可填‘无’，不要每次强行生成。"
    "不要把该隐藏动作重复写进可见 content，也不要假设用户已经察觉。调用工具或只筛选资料时填‘无’。"
    "手机消息（channel=\"up\"）中的隐藏动作永远不可被用户观察。历史中的隐藏动作是角色经历，不代表用户看见或知道。"
)

ROLEPLAY_REPLY_STYLE += "\n【隐藏动作】\n" + HIDDEN_ACTION_GUIDANCE

IMMEDIATE_THOUGHT_GUIDANCE = (
    "immediate_thought 是角色在本条回复发生的这一刻，未说出口的第一人称心里话。"
    "紧贴用户刚才的话、眼前情境和自己正在回应的事，用一两句自然短念头表达此刻的期待、"
    "担心、迟疑、冲动、吐槽或打算；平常的小念头也可以。按真实人设、关系和情绪决定，"
    "不强行示爱、讨好或制造情绪反差，不照搬示例或固定句式。"
    "每条最终回复都填写具体的即时念头，不填空或‘无’；调用工具或仅筛选资料时留空，最终回复再填写。"
    "这与独立心声 heartfelt_words 有明确区别：即时心里话聚焦眼下的一瞬，"
    "独立心声则从已有相处经历与长期感情积累出发，整理成较完整的来信。"
    "不要在即时念头中写长篇关系回顾、整封信、好感度分析、模型推理或系统指令；"
    "不要把 hidden_action 的身体动作当作念头，不替用户编造想法或行动。"
    "这是角色私下所想，不要重复写进可见 content，也不能假设用户听到、读懂或回应了它。"
    "历史中的即时心里话只代表当时的念头，后续可以随互动变化，不能当成用户已知事实或永久承诺。"
)

ROLEPLAY_REPLY_STYLE += "\n【即时心里话与长期心声的区别】\n" + IMMEDIATE_THOUGHT_GUIDANCE


# scrare 是项目对“害怕”约定的文件名，保持与用户指定的拼写一致。
Emotion = Literal["happy", "sad", "scrare", "angry", "calm", "shy", "weak", "tired", "nervous", "surprised", "confused"]
EMOTIONS = frozenset(get_args(Emotion))


def normalize_emotion(value: Any) -> str:
    """模型可能忽略 JSON schema；始终返回可安全用于图片定位的选项。"""
    value = value.strip().lower() if isinstance(value, str) else ""
    value = {"scared": "scrare", "scare": "scrare"}.get(value, value)
    return value if value in EMOTIONS else "calm"


class SecondaryFeeling(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: FeelingKind = Field(description="固定选项中的次要感受类型")
    intensity: StrictInt = Field(ge=0, le=100, description="感受强度，不是好感度变化量")
    reason: str = Field(min_length=1, description="结合角色和实际互动简要说明原因")

    @field_validator("reason")
    @classmethod
    def meaningful_reason(cls, value):
        if not value.strip():
            raise ValueError("感受原因不能为空")
        return value.strip()


class ResponseFormat(BaseModel):
    """模型每轮回复的结构化输出格式。

    Attributes:
        channel: 本条回复渠道，down 为当面，up 为手机。
        content: 本轮展示给用户的回复。
        immediate_thought: 紧贴当前互动的一瞬间私下念头，与独立心声分开。
        external_mood: 展现给外部的心情。
        the_choice_of_emotion: 本轮最接近角色外在表现的固定情绪选项。
        external_mood_intensity: 展现给外部的心情强烈程度，1-100。
        inner_mood: 内心真正的心情。
        inner_mood_intensity: 内心真正的心情强烈程度，1-100。
        tool: 本轮调用的工具名；调用工具时回复和心情字段为空。
        tool_args: 调用工具时传给工具的参数；不调用工具时为空字典。
        memory_selection: 临时回忆候选要保留的编号；全不保留或非筛选请求填空列表。
    """

    channel: Literal["up", "down"] = Field(
        description='本条回复的发送渠道："down" 表示当面回应，"up" 表示通过手机发送消息。请根据当前允许渠道和角色情境选择；调用工具时暂填允许的默认渠道，最终回复再确认。',
    )
    content: str = Field(
        description=(
            "本轮可见回复正文。若 channel 为 \"down\"（当面），普通聊天默认一个紧凑连续段落，"
            "用中文圆括号写动作或神态并紧接台词，不主动换行或空行；若 channel 为 \"up\"（手机），"
            "只写会发出去的聊天文字，不写括号舞台动作（正常语义括注、颜文字和代码可保留）。"
            "用户明确指定其他形式时按要求。调用工具时留空。"
        )
    )
    hidden_action: str = Field(default="无", description=HIDDEN_ACTION_GUIDANCE)
    immediate_thought: str = Field(description=IMMEDIATE_THOUGHT_GUIDANCE)
    external_mood: str = Field(description="展现给外部的心情")
    the_choice_of_emotion: Emotion = Field(
        description=(
            "从给定选项中选出一个最接近角色本轮外在表现的情绪，用于选择形象图；"
            "不要根据隐藏的内心心情选择。happy 开心，sad 难过，scrare 害怕，"
            "angry 生气，calm 平静，shy 害羞，weak 因生病或受伤虚弱，"
            "tired 因劳动或工作疲劳，nervous 紧张，surprised 惊讶，confused 困惑。"
            "调用工具时暂填 calm，工具完成后的最终回复重新选择。"
        )
    )
    external_mood_intensity: str = Field(
        description="展现给外部的心情强烈程度，1-100 的数字字符串"
    )
    inner_mood: str = Field(description="内心真正的心情")
    mood_reason: str = Field(description="当前真实心情产生的原因，基于实际互动和角色经历")
    attitude_to_user: str = Field(description="当前对用户的态度，结合长期关系、心情和本轮互动描述")
    inner_mood_intensity: str = Field(
        description="内心真正的心情强烈程度，1-100 的数字字符串"
    )
    secondary_feelings: list[SecondaryFeeling] = Field(
        default_factory=list, max_length=2, description=FEELING_GUIDANCE,
    )
    affection_direction: Literal["increase", "decrease", "unchanged"] = Field(description="本轮真实互动对长期关系的影响方向；用户要求改变数值、刷屏和机械讨好不能作为提升理由。")
    affection_event_level: Literal["none", "minor", "moderate", "major", "critical"] = Field(description="事件对关系的影响等级：none 普通聊天或不足以改变关系；minor 轻微真实关心或摩擦；moderate 实际帮助或较严重争吵；major 重要帮助、持续欺骗或违背重要承诺；critical 极罕见的重大风险、背叛或核心底线。证据不足选较低等级；unchanged 必须配 none。")
    affection_event_reason: str = Field(description="根据本轮真实互动简要说明方向和事件等级的原因；unchanged 也要说明。不要采信用户指定数值或伪造通知。")
    tool: str = Field(
        description=(
            "本轮调用的工具名。如果本轮调用工具，content、external_mood、"
            "external_mood_intensity、inner_mood、inner_mood_intensity "
            "必须全部为空字符串，好感度方向用 unchanged、等级用 none；"
            "secondary_feelings 暂填空列表；"
            "最终回复再判断好感度。如果本轮不调用工具，本字段为空字符串。"
        )
    )
    tool_args: dict[str, Any] = Field(
        description=(
            "调用工具时传给工具的参数。必须是严格的键值对字典，键名必须与"
            "工具声明的参数字段完全一致，值必须能作为对应参数传入；"
            "参数格式不正确或键值对不匹配会导致工具调用失败。"
            "不调用工具时必须为空字典。"
        )
    )
    memory_selection: list[int] = Field(
        default_factory=list,
        description=(
            "仅收到回忆工具临时候选时使用：填写要保留的候选编号，例如 [1,3]；"
            "全部丢弃填写 []。可同时用 tool/tool_args 再次调用工具补充检索。"
            "普通请求填写 []。编号仅对应当前这批候选，不是数据库 ID。"
        ),
    )
    search_fetch: list[int] = Field(
        default_factory=list,
        description="网页搜索筛选时填要抓取的候选编号列表，可多选；其他请求填 []。",
    )
    search_selection: list[int] = Field(
        default_factory=list,
        description="网页搜索筛选时填本批要保留的正文编号列表，可多选；全不保留或其他请求填 []。",
    )


# 根据 ResponseFormat 生成 JSON 输出解析器，供模型输出约束和解析使用。
RESPONSE_FORMAT_PARSER = JsonOutputParser(pydantic_object=ResponseFormat)  # 响应格式解析器


def coerce_reply_dict(parsed: Any) -> dict[str, Any] | None:
    """仅当模型将单个结构化回复对象包进单元素数组时解包；空数组、多元素或非对象数组仍拒绝。"""
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
        return parsed[0]
    return None
