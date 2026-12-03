"""自动判断交互距离用的虚构中文场景示例库。

按“未跨界（stay）/ 变 far（to_far）/ 变 near（to_near）”三类标注，
每个场景组含多条近义改写；检索时同一场景组最多计一票。
示例仅作语义距离参考，不复用测试验收的保留样本。
"""

from backend.chat.outputs import DISTANCE_FAR, DISTANCE_NEAR

CORPUS_VERSION = "2026-11-17-v1"

LABEL_STAY = "stay"
LABEL_TO_FAR = "to_far"
LABEL_TO_NEAR = "to_near"


def _item(example_id: str, group: str, label: str, context: str, speaker: str, utterance: str) -> dict[str, str]:
    return {
        "id": example_id,
        "group": group,
        "label": label,
        "context": context,
        "speaker": speaker,
        "utterance": utterance,
    }


DISTANCE_CORPUS: tuple[dict[str, str], ...] = (
    # ===== 变 far（当前处于 near，一方真实离开、结束当面相处） =====
    _item("f01a", "far_train_depart", LABEL_TO_FAR, "两人在火车站送行", "玩家", "检票口关了，我上了列车，车厢已经慢慢驶出站台了。"),
    _item("f01b", "far_train_depart", LABEL_TO_FAR, "两人在月台道别", "角色", "列车启动开走了，我透过车窗朝月台上的你摆了摆手。"),
    _item("f02a", "far_goodbye_door", LABEL_TO_FAR, "在楼下或门前道别", "角色", "那我先回去了，关上门我就下楼了，晚上到家再联系。"),
    _item("f02b", "far_goodbye_door", LABEL_TO_FAR, "晚上送别后分开", "玩家", "我朝你挥手告别，转身沿着街灯独自走回自己小区了。"),
    _item("f03a", "far_taxi_leave", LABEL_TO_FAR, "刚结束见面在路边", "玩家", "我坐上出租车关好车门，司机已经掉头开向高架了。"),
    _item("f03b", "far_taxi_leave", LABEL_TO_FAR, "在餐厅门口告别", "角色", "网约车到了，我钻进后座关上车门，车子慢慢汇入车流。"),
    _item("f04a", "far_back_own_home", LABEL_TO_FAR, "各自结束活动分别回去", "玩家", "我们各自散了，我已经走回自己宿舍，刚换好拖鞋。"),
    _item("f04b", "far_back_own_home", LABEL_TO_FAR, "两人分开回家", "角色", "刚才在路口分头之后，我也已经回到自己公寓了。"),
    _item("f05a", "far_flight_boarding", LABEL_TO_FAR, "在机场航站楼送别", "玩家", "我过安检走进登机口了，飞机马上滑行起飞，落地给你报平安。"),
    _item("f05b", "far_flight_boarding", LABEL_TO_FAR, "出差前告别", "角色", "登机广播响了，我收好登机牌走进廊桥，过几天出差回来再见。"),
    _item("f06a", "far_subway_split", LABEL_TO_FAR, "高峰期一起赶地铁", "玩家", "屏蔽门刚好在我进去之后合上了，你没挤上来，地铁开走了。"),
    _item("f06b", "far_subway_split", LABEL_TO_FAR, "地铁换乘时分开", "角色", "门铃一响我就先被挤进车厢了，隔着玻璃看你在站台上越来越远。"),
    _item("f07a", "far_go_work_alone", LABEL_TO_FAR, "早饭后一方出门去上班", "角色", "时间不早了，我拎着包出门赶班车去公司，你一个人在家好好休息。"),
    _item("f07b", "far_go_work_alone", LABEL_TO_FAR, "课间结束后分别去不同楼栋", "玩家", "我先抱着电脑回实验室了，下课我们再发消息约晚饭。"),
    _item("f08a", "far_step_out_cafe", LABEL_TO_FAR, "在咖啡馆聊天后起身离去", "角色", "我拿起伞推开咖啡馆的门走了出去，很快拐过街角不见了。"),
    _item("f08b", "far_step_out_cafe", LABEL_TO_FAR, "争执后一人离开房间", "玩家", "我把钥匙放在玄关柜上，直接推门出去下楼了。"),
    _item("f09a", "far_bus_drive_off", LABEL_TO_FAR, "在公交站等车", "玩家", "我的那路公交到了，我刷卡上车，车子已经开出站了。"),
    _item("f09b", "far_bus_drive_off", LABEL_TO_FAR, "送对方上大巴", "角色", "长途大巴已经驶出客运站了，我看着窗外的路牌越来越快。"),
    _item("f10a", "far_gate_close", LABEL_TO_FAR, "送到校门或公司楼下", "玩家", "我刷卡进了办公楼闸机，电梯上去了，晚上回家再说。"),
    _item("f10b", "far_gate_close", LABEL_TO_FAR, "送到小区门禁外", "角色", "我刷卡走进楼栋大门，听见身后门禁锁扣合上，乘电梯上楼了。"),
    _item("f11a", "far_separate_city", LABEL_TO_FAR, "一起旅行结束各自返程", "角色", "我坐上回南方的动车了，你留在北方那边注意保暖。"),
    _item("f11b", "far_separate_city", LABEL_TO_FAR, "假期结束离校回家", "玩家", "我坐的大巴已经上了高速，离开这座城市了。"),
    _item("f12a", "far_walk_away_alone", LABEL_TO_FAR, "在公园长椅说话后离开", "角色", "我站起身把外套穿好，顺着林荫小道一个人走出了公园。"),
    _item("f12b", "far_walk_away_alone", LABEL_TO_FAR, "在书店道别", "玩家", "我先把借的书拿去还了，自己骑单车穿过路口回去了。"),

    # ===== 变 near（当前处于 far，双方真实会合、处于同一现场） =====
    _item("n01a", "near_open_door_meet", LABEL_TO_NEAR, "一方在门外敲门等待", "角色", "我拉开防盗门让你进来，两人并排站在玄关换鞋。"),
    _item("n01b", "near_open_door_meet", LABEL_TO_NEAR, "在门口按门铃", "玩家", "门打开了，我走进客厅把买好的热豆浆递到你面前。"),
    _item("n02a", "near_sit_across_cafe", LABEL_TO_NEAR, "约好在咖啡馆碰面", "玩家", "我推开店门一眼看见角落里的你，走过去在你对面的座位坐下。"),
    _item("n02b", "near_sit_across_cafe", LABEL_TO_NEAR, "约在图书馆自习室", "角色", "我拎着书包走近靠窗那张长桌，拉开你身旁的椅子坐下来。"),
    _item("n03a", "near_scene_face_to_face", LABEL_TO_NEAR, "之后在公司或学校重逢", "玩家", "清晨在电梯口撞个正着，我们肩并肩站在角落里看着楼层数字。"),
    _item("n03b", "near_scene_face_to_face", LABEL_TO_NEAR, "隔天傍晚重新聚在一起", "角色", "晚自习前的走廊里，我们靠在栏杆旁一起分吃同一盒草莓。"),
    _item("n04a", "near_board_same_car", LABEL_TO_NEAR, "刚才错开一班车或在站台等待", "玩家", "我在这一站赶上了同一班地铁，挤到车厢中部站到了你身边。"),
    _item("n04b", "near_board_same_car", LABEL_TO_NEAR, "一方开车来接人", "角色", "车停在你脚边，我摇下副驾车窗让你上来，你拉开车门坐了进来。"),
    _item("n05a", "near_come_home_meet", LABEL_TO_NEAR, "一方此前出门在外，现在回到家", "玩家", "我拧开家门进来，看见你正系着围裙在厨房切菜。"),
    _item("n05b", "near_come_home_meet", LABEL_TO_NEAR, "下班回到共同住处", "角色", "钥匙转动门锁，我走进客厅放下背包，顺手揉了揉沙发上你的头发。"),
    _item("n06a", "near_station_pickup", LABEL_TO_NEAR, "出差返程在车站汇合", "角色", "我拖着行李箱走出到达口，径直走到护栏外等着的你面前。"),
    _item("n06b", "near_station_pickup", LABEL_TO_NEAR, "从外地回来见第一面", "玩家", "刚出站台我就看见你举着伞站在雨棚下，小跑过去和你并排站着。"),
    _item("n07a", "near_tap_shoulder", LABEL_TO_NEAR, "此前各自活动，后来找过来", "玩家", "我顺着操场跑道一路走到你身后，轻轻拍了一下你的肩膀。"),
    _item("n07b", "near_tap_shoulder", LABEL_TO_NEAR, "在商场约会集合", "角色", "我从扶梯上来走到奶茶店门口，伸手接过你手里提着的购物袋。"),
    _item("n08a", "near_desk_arrive", LABEL_TO_NEAR, "在办公室或教室汇合", "玩家", "我拿着两份打印好的表格走到你办公桌旁，俯身指给你看第三行。"),
    _item("n08b", "near_desk_arrive", LABEL_TO_NEAR, "放学后在教室门口等", "角色", "我抱着几本练习册走进教室，坐到了你旁边的空位上。"),
    _item("n09a", "near_hospital_room", LABEL_TO_NEAR, "一方在病房休息，另一方赶来看望", "玩家", "我轻轻推开病房门走进去，在病床边的小凳子上坐下。"),
    _item("n09b", "near_hospital_room", LABEL_TO_NEAR, "来医务室找人", "角色", "我拎着温热的小米粥走进房间，坐在床沿把勺子递到你手里。"),
    _item("n10a", "near_downstairs_come_down", LABEL_TO_NEAR, "一方在楼下等，另一方下楼了", "角色", "我裹好外套坐电梯下楼，推开单元门走到你面前。"),
    _item("n10b", "near_downstairs_come_down", LABEL_TO_NEAR, "一方从楼上下来接人", "玩家", "你听见消息后下楼跑出单元门，我们俩并肩站在路灯下。"),
    _item("n11a", "near_rooftop_join", LABEL_TO_NEAR, "各自在楼内，后来到同一地点", "角色", "我推开天台的铁门，看见你正趴在栏杆上吹风，便走过去靠在你旁边。"),
    _item("n11b", "near_rooftop_join", LABEL_TO_NEAR, "在公园入口汇合", "玩家", "刚进北门我就找到了石阶旁的你，把多买的那瓶乌龙茶塞给你。"),
    _item("n12a", "near_together_dining", LABEL_TO_NEAR, "重新聚在餐桌前", "玩家", "火锅冒起热气，我们面对面坐在隔断卡座里一起夹菜说话。"),
    _item("n12b", "near_together_dining", LABEL_TO_NEAR, "早上在餐桌碰面", "角色", "隔天清晨我端着刚烤好的吐司坐回餐桌对面，把果酱推向你。"),

    # ===== 未跨界（stay）：共同移动、原地换座、折返、计划、否定、第三人、回忆、梦境、远程通话、单独到达 =====
    _item("s01a", "stay_walk_together", LABEL_STAY, "两人并肩在外面", "玩家", "走吧，我们一路顺着河堤散步回去，边走边聊。"),
    _item("s01b", "stay_walk_together", LABEL_STAY, "两人一起乘车出行", "角色", "我们一起坐这趟地铁去市区，坐在靠门的双人座上晃过去。"),
    _item("s02a", "stay_change_seat", LABEL_STAY, "两人在同一房间或店里", "玩家", "这里空调风太直了，我挪到你斜对面的空位坐着。"),
    _item("s02b", "stay_change_seat", LABEL_STAY, "两人在客厅或书房", "角色", "我起身走到窗边拉上百叶窗，又回来坐到地毯上靠着沙发。"),
    _item("s03a", "stay_same_building_chore", LABEL_STAY, "两人在家里相处", "角色", "我去厨房把炖汤的火关小一点，端着两碟水果很快回到餐桌边。"),
    _item("s03b", "stay_same_building_chore", LABEL_STAY, "两人在教室或宿舍", "玩家", "我去走廊接了杯热水就回来坐在原位上了。"),
    _item("s04a", "stay_abort_departure", LABEL_STAY, "刚打算离开又折返", "玩家", "我刚拉开门迈出去一步，忽然想起忘拿东西又退回客厅坐到你旁边。"),
    _item("s04b", "stay_abort_departure", LABEL_STAY, "差点分开但最终没走成", "角色", "我拎着箱子走到检票口前还是改签了，又退出来站回你身旁。"),
    _item("s05a", "stay_plan_future_leave", LABEL_STAY, "两人现在坐在一起聊天", "玩家", "后天上午我才坐高铁去外地，这两天先好好待在这边。"),
    _item("s05b", "stay_plan_future_leave", LABEL_STAY, "两人共进晚餐时谈日程", "角色", "下周一我就要去外地集训半个月，到时候只能给你发短信了。"),
    _item("s06a", "stay_plan_future_meet", LABEL_STAY, "两人分别在不同地方发消息", "玩家", "下周五放假我就坐动车回去找你，请你吃那家烤肉。"),
    _item("s06b", "stay_plan_future_meet", LABEL_STAY, "双方异地通消息", "角色", "等这个月底忙完项目，我就请假飞过去看你。"),
    _item("s07a", "stay_on_the_way", LABEL_STAY, "两人约好碰面但还在路上", "玩家", "我刚出地铁站在过红绿灯呢，大概还有十分钟才能到店里。"),
    _item("s07b", "stay_on_the_way", LABEL_STAY, "对方还在家中等待", "角色", "我才刚打上车往你那边赶，路上稍微有点堵，先别下来。"),
    _item("s08a", "stay_downstairs_still_apart", LABEL_STAY, "一人在楼上屋里，另一人在楼下门外", "玩家", "我已经到你家单元楼底下了，先在花坛边站着，你慢慢换衣服。"),
    _item("s08b", "stay_downstairs_still_apart", LABEL_STAY, "一人在小区门口等", "角色", "我在你们宿舍楼下传达室旁边了，你收拾好再下来找我。"),
    _item("s09a", "stay_negate_leave", LABEL_STAY, "刚才怀疑对方离开了", "玩家", "我没走远呀，一直在旁边的椅子上坐着等你回神。"),
    _item("s09b", "stay_negate_arrive", LABEL_STAY, "本来想赶过去见面", "角色", "本来打算今天下午过去找你的，结果临时有会没能去成。"),
    _item("s10a", "stay_third_person_leave", LABEL_STAY, "三个人在一起说话", "玩家", "小周刚拎包先下楼打车走了，屋里现在只有我们两个。"),
    _item("s10b", "stay_third_person_meet", LABEL_STAY, "两人分开，第三人去找另一方", "角色", "听说小陈刚才已经去你工作室坐着陪你加班了，那你别太累。"),
    _item("s11a", "stay_memory_past", LABEL_STAY, "回忆以前的经历", "玩家", "记得去年冬天你在机场送我过安检的时候，还一直叮嘱我多穿衣。"),
    _item("s11b", "stay_memory_past", LABEL_STAY, "怀念曾经一起的日子", "角色", "想起上个月我们面对面坐在图书馆靠窗一排写论文的下午，真让人怀念。"),
    _item("s12a", "stay_dream_scene", LABEL_STAY, "清晨刚醒来讲述昨晚的梦", "玩家", "昨晚我做梦梦见你突然推门走进我房间，醒来发现屋里还是空的。"),
    _item("s12b", "stay_dream_scene", LABEL_STAY, "闲聊奇怪的梦境", "角色", "我刚才打盹梦见自己坐上火车开走了，吓了一跳，其实还靠在你肩上呢。"),
    _item("s13a", "stay_video_voice_call", LABEL_STAY, "双方分处两地用手机联系", "玩家", "打开摄像头和你连线说话，看着屏幕里的你仿佛人就在眼前。"),
    _item("s13b", "stay_video_voice_call", LABEL_STAY, "异地开语音陪伴", "角色", "听着耳机里传来的呼吸声，真有种你就坐在我对面的错觉。"),
    _item("s14a", "stay_arrive_home_alone", LABEL_STAY, "双方原本就在不同城市", "玩家", "我独自开门回到家了，屋里安安静静的，先泡碗面吃。"),
    _item("s14b", "stay_arrive_home_together", LABEL_STAY, "刚才两人结伴同行回来", "角色", "总算一起进屋到家了，快把雨衣脱下来挂门口吧。"),
    _item("s15a", "stay_ordinary_chat_near", LABEL_STAY, "两人同处一室日常对话", "玩家", "桌上的茶有点凉了，要不要我帮你再续点热水？"),
    _item("s15b", "stay_ordinary_chat_far", LABEL_STAY, "两地线上日常聊天", "角色", "我这边窗外刚刚下起小雨，你那边今天天气怎么样？"),
)


def format_corpus_text(context: str, speaker: str, utterance: str) -> str:
    ctx = (context or "").strip()
    spk = (speaker or "").strip() or "说话人"
    utt = (utterance or "").strip()
    if ctx:
        return f"背景：{ctx}\n{spk}：{utt}"
    return f"{spk}：{utt}"


def eligible_corpus(current_distance: str) -> list[dict[str, str]]:
    if current_distance == DISTANCE_NEAR:
        allowed = {LABEL_STAY, LABEL_TO_FAR}
    elif current_distance == DISTANCE_FAR:
        allowed = {LABEL_STAY, LABEL_TO_NEAR}
    else:
        raise ValueError("交互距离无效")
    return [item for item in DISTANCE_CORPUS if item["label"] in allowed]
