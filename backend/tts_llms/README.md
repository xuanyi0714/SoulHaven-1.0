# TTS 提供商适配

此目录按用户指定放置新增服务商，每家一个 Python 文件；`backend/TTS/tts_main.py` 保持六个统一方法，`backend/TTS/factory.py` 按 `settings.tts` 构造。原阿里云及自定义协议包装文件继续保留在原目录。自定义包装支持选择现有阿里云、硅基流动、智谱、豆包语音和 DeepSeek 协议，旧配置默认阿里云；所选协议的路径、鉴权、响应与能力由对应适配器承接，地址只使用玩家所填服务前缀。参考模型和声线不等于兼容服务实际支持；豆包仍按其资源 ID 协议处理，DeepSeek 格式不发送 model。构造与重启恢复不联网，不创建音色，也不读聊天历史。

| 文件 / 类 | 支持 | 明确边界 |
| --- | --- | --- |
| `siliconflow.py` / `SiliconFlowTTS` | 合成、克隆、show/delete/delete_all | 无文字设计；克隆必须传 `reference_text`，账号需实名认证；内置目录核对 CosyVoice2 的 8 个声线 |
| `zhipu.py` / `ZhipuTTS` | GLM-TTS 合成、GLM-TTS-Clone、show/delete/delete_all | 无文字设计；先上传本次参考文件，用后尝试删除该临时文件；只查询 PRIVATE 音色，克隆得到的 ID 可用 glm-tts 合成 |
| `volcengine.py` / `VolcengineTTS` | 豆包 V3 合成、文字设计、克隆、按 ID 查询 | 新版语音 API Key；设计需购买空槽位，克隆可新建后付费 ID；未核实 Key 鉴权的批量列表/删除，相关方法明确报错，不伪装成功 |
| `deepseek.py` / `DeepSeekTTS` | 官方 tools/tts 内置声线合成 | 无自定义音色；show 返回空列表，设计/克隆/删除报不支持；本地 model 标识 deepseek-tts 不传给官方接口 |

`common.py` 提供无密钥回显的 HTTP 错误、参考音频与 WAV 校验、PCM 包装和调音校验；`catalog.py` 提供能力及内置声线子集。所有对象都保留 model/api_key 构造参数。可选 `synthesis` 保存不同提供商实际支持的参数：硅基 `speed/gain`，智谱 `speed/volume`，豆包 `speech_rate/loudness_rate/pitch`。每次 invoke 可用同名关键字覆盖；值和范围均在请求前校验，不跨提供商透传。

接口层仍先保存 pending 候选与 Key 编码配置，再准备固定文字试听。豆包新设计/克隆只下载注册 demo，CDN 下载不携带 API Key，避免调用 invoke 导致后付费槽位转正；demo 可以为 WAV 或 MP3，按真实格式保存及返回。保留不激活槽位；移出不会调用不存在的云端删除接口。未转正后付费音色会由服务方按 7 天规则清理；已转正或预付费音色由玩家在服务商控制台管理。正式 invoke 的后付费槽位费用仍由服务方规则决定。

`settings.tts.protocol`（自定义）、`synthesis`、可选 `speaker_id` 经现有角色 API 校验、创建、save_settings/load_settings 及 build_tts 读写恢复；未知外层配置保留，嵌套 Key 沿用 Base64 编解码。声音档案 `voices/<本机ID>/record.json` 同样保存调音参数；公开响应不含 Key、签名试听 URL 或完整连接配置。

核对日期：2026-11-15。官方来源：

- [硅基流动 TTS 指南](https://docs.siliconflow.cn/docs/userguide/capabilities/text-to-speech)、[上传克隆](https://docs.siliconflow.cn/docs/api/uploads-audio-voice-post)、[列表](https://docs.siliconflow.cn/docs/api/audio-voice-list-get)、[删除](https://docs.siliconflow.cn/docs/api/audio-voice-deletions-post)。
- [智谱语音合成](https://docs.bigmodel.cn/api-reference/模型-api/文本转语音)、[克隆](https://docs.bigmodel.cn/api-reference/模型-api/音色复刻)、[列表](https://docs.bigmodel.cn/api-reference/模型-api/音色列表)、[删除](https://docs.bigmodel.cn/api-reference/模型-api/删除音色)、[文件上传](https://docs.bigmodel.cn/api-reference/文件-api/上传文件)。
- [豆包 HTTP 合成](https://docs.volcengine.com/docs/doubao-voice/unidirectional-streaming-text-to-speech-http?lang=zh)、[文字设计](https://docs.volcengine.com/docs/doubao-voice/sound-design-api?lang=zh)、[V3 克隆](https://docs.volcengine.com/docs/doubao-voice/sound-replica-api-v3?lang=en)、[内置音色目录](https://docs.volcengine.com/docs/doubao-voice/tone-list-3?lang=zh)、[槽位与后付费规则](https://docs.volcengine.com/docs/doubao-voice/sound-replication-ord-erin-gand-usage-guide?lang=zh)。
- [DeepSeek TTS API](https://api-docs.deepseek.com/api/tts/)、[能力与限制](https://api-docs.deepseek.com/guides/tts/)。

现有 llms 列表中的 Kimi/Ollama 尚未核实官方独立 TTS HTTP 接口；other/claude_other 是泛指对话兼容服务，未据此虚构音色接口。隔离测试覆盖协议与存储，新增服务尚未用真实账号联调；目录不等同于账号权限或实际音质保证。

创建角色可用 `voice_record_id` 选择本机已试听并保留的声音；服务端复制其连接配置与调音参数写入角色 settings.tts，Key 不经浏览器回传。移出本机声音记录不自动修改已绑定角色的配置快照。
