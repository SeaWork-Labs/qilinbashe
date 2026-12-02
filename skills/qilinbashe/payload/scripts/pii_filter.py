# pii_filter.py: 运行时依赖脚本（技能运行调用）
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pii_filter.py — PII 脱敏共享模块（v5.3.0 建立；v8.15.1 三入口统一到单一跨度引擎）

本模块为 scripts/ 目录下所有脚本的唯一 PII 正则来源，消除复制粘贴导致的口径不一致。

结构化 PII 统一口径（v5.3.0）：
  - 身份证号：18 位（17 位数字 + 末位数字/X/x），前后无数字邻接
  - 手机号：1[3-9] 开头的 11 位数字，前后无数字邻接
  - 银行账户：16-19 位连续数字，前后无数字邻接
  - 脱敏替换：统一为 ****

v8.15.1 变更（三入口等价由构造保证）：
  ① 姓名／住址识别收敛为**单一跨度引擎** _pii_spans()：mask_reversible（可逆网关）、
     pii_ctx_mask（上下文入口）、pii_mask_all（输出侧入口）共用同一份跨度结果，
     不再三处各写一套正则——“同一句三入口跨度数量一致”从宣称变成结构事实。
  ② 住址六类字段（住址／住所地／户籍地／现住址／居住地／送达地址）**含无冒号写法**
     一并进入不可逆出口；“住＋行政区划”弱锚保留且不再吞字段字（先字段后弱锚）。
  ③ 姓名改为“最长候选＋后接语境判定”，取消尾字裁剪：复姓（欧阳／司马／上官…)不再漏脱，
     王志刚／李建才／张永和等三字名不再被裁成两字，陈强登记／周红梅驾驶不再漏网。
  ④ 计数 pii_ctx_count 与掩码同源，未命中不再报 0 而实际已掩码。

使用方式（其他脚本 import）：
  from pii_filter import pii_scan, pii_mask, pii_count, PII_PATTERNS          # 结构化
  from pii_filter import pii_ctx_scan, pii_ctx_mask, pii_mask_all            # 非结构化（输出侧兜底）

注：姓名、住址的**语义级**判断仍以 LLM 层规则为主（见 references/自检证明与测试摘要.md 第七章）；
本模块的上下文规则是**脚本级兜底**，用于输出前防漏检，不替代 LLM 层脱敏。
"""

import re

# ── 统一结构化 PII 正则（v5.3.0：6 个脚本共用此口径）──
# 口径来源：markdown_to_docx.py / multimodal_ingest.py 的 PII_PATTERNS（最严格版，
# 含前后断言 (?<![0-9]) / (?![0-9]) 防止误匹配长数字子串）
PII_PATTERNS = [
    (r"(?<![0-9])[0-9]{17}[0-9Xx](?![0-9])", "身份证号"),
    (r"(?<![0-9])1[3-9][0-9]{9}(?![0-9])", "手机号"),
    (r"(?<![0-9])[0-9]{16,19}(?![0-9])", "银行账户"),
    (r"(?<![0-9A-Za-z._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![0-9A-Za-z.-])", "邮箱"),
    (r"[\u4e00-\u9fff][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9\u6302\u5b66\u8b66\u6e2f\u6fb3]", "车牌号"),
]

# 脱敏替换正则（与原 markdown_to_docx / voice_transcribe / realtime_transcribe 的 pii_mask 一致）
_MASK_RE = re.compile(r"(?<![0-9A-Za-z])(?:[0-9]{17}[0-9Xx]|[0-9]{11,})(?![0-9A-Za-z])")
# v8.11.2：邮箱与车牌号脱敏（与 PII_PATTERNS 新增两项同口径）
_MASK_RE2 = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
                       r"|[\u4e00-\u9fff][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9\u6302\u5b66\u8b66\u6e2f\u6fb3]")

# ── 案号（v8.10.1 起沿用：年度＋法院代字＋序号）──
_CASE_RE = re.compile(r"[（(]\s*\d{4}\s*[）)][\u4e00-\u9fa5]{0,6}\d{0,6}[\u4e00-\u9fa5]{0,6}\d{1,6}号")

# ── 角色标签（v8.15.1：补第三人／证人／鉴定人／申请执行人／被执行人等行业高频角色）──
_ROLE_RE = re.compile(
    r"(?P<p>委托代理人|委托代理律师|申请执行人|被执行人|法定代表人|犯罪嫌疑人|被告人|被害人|"
    r"委托代理人|原告|被告|第三人|证人|鉴定人|上诉人|被上诉人|申请人|被申请人|委托人|代理人|辩护人|"
    r"当事人|债权人|债务人|监护人|户主|经办人|承租人|出租人|买受人|出卖人|借款人|出借人|担保人|"
    r"保证人|业主|甲方|乙方|丙方|收货人|联系人|签字人|负责人|股东|董事|监事|员工|职工|村民|居民)")

# ── 姓名用字表（v8.15.1：单姓＋复姓，复姓优先匹配）──
_SURNAME1 = ("赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛岳佟岑仝迟官过佘麦缪邬宓逄蔺禚郗钭栾莘"
             "范彭郎鲁韦昌马苗凤花方俞任袁柳唐罗薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮齐康伍余元卜顾孟平"
             "黄和穆萧尹湛汪祁毛禹狄米贝明臧计伏成戴宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童"
             "颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸"
             "左石崔吉龚程嵇邢滑裴陆荣翁荀羊惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬"
             "全郗班仰秋仲伊宫宁仇栾暴甘钭历戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖"
             "卓蔺屠蒙池乔阴胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍却璩桑桂濮牛寿通边扈燕冀郏浦尚农温"
             "别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳沃利蔚"
             "越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游竺权逯盖益桓公")
_COMPOUND = frozenset((
    "欧阳 司马 上官 诸葛 司徒 夏侯 东方 皇甫 尉迟 公孙 慕容 长孙 宇文 令狐 钟离 端木 拓跋 呼延 万俟 "
    "闻人 赫连 澹台 公冶 宗政 濮阳 淳于 单于 太叔 申屠 公羊 轩辕 南宫 独孤 段干 百里 东郭 西门 第五 "
    "梁丘 左丘 东门 微生 羊舌 乐正 壤驷 谷梁 夹谷 巫马 公西 漆雕 北宫 成公 仲孙 叔孙 士孙").split())
# 角色与姓名之间的连接成分（“法定代表人为张三”“当事人系李四”）
_CONN = ("为", "是", "系", "叫", "名")
# 虚词尾字：姓名后接这些字，说明该字不属于姓名（不再裁尾，改为“短候选优先”判据）
_FUNC_TAIL = frozenset("的了在于与及等或被向给替均都还又再就即已未不将因对为是有由按依经曾亦且并则而各本该其和")
# 姓名后接动词／状态语（多字优先匹配；“刚／才／和／强”等常见名字尾字一律不入此表）
# v8.15.2：按 ST N-1／WB P1-1／DX N1 三份报告点名的漏脱动词一次性补齐（法律文书高频动作词），
#          不再靠“判决句式碰运气”；表内词只用于判定姓名边界，不参与“是不是姓名”（后者由姓氏校验决定）。
_VERB_HEAD = (
    "起诉", "上诉", "答辩", "陈述", "申请", "委托", "代理", "签署", "签订", "签字", "登记", "驾驶", "承租",
    "借款", "欠款", "还款", "付款", "支付", "赔偿", "主张", "提出", "提交", "收到", "收取", "出具", "提供",
    "负责", "担任", "担任", "到庭", "未到庭", "缺席", "不适用", "无异议", "不详", "待补充", "已故", "死亡",
    "离职", "在职", "联系", "送达", "户籍", "住址", "住所", "身份证", "电话", "手机", "共同", "分别", "作为",
    "同意", "拒绝", "确认", "承认", "否认", "表示", "认为", "要求", "起诉状", "答辩状", "证据", "材料",
    "款项", "车辆", "房屋", "位于", "租住", "居住", "涉嫌", "系", "向", "与", "及", "或", "被", "在", "住",
    # v8.15.2 新增：判决书／答辩状／笔录里“姓名紧跟动作”的最高频写法
    "履行", "撤诉", "应诉", "反诉", "抗诉", "申诉", "胜诉", "败诉", "辩称", "辩解", "质证", "举证", "作证",
    "出庭", "退庭", "捺印", "按印", "辨认", "指认", "陪同", "同行", "交付", "接收", "领取", "到场", "离开",
    "返回", "任职", "承包", "租赁", "购买", "出售", "转让", "抵押", "质押", "保证", "催告", "催收", "签收",
    "拒收", "退还", "返还", "清偿", "抵销", "辞职", "退休", "受伤", "报警", "报案", "发生", "导致", "造成",
    "致使", "引发", "授权", "追认", "撤销", "解除", "终止", "续订", "订立", "变更", "注销", "清算", "解散",
    "破产", "重整", "和解", "调解", "仲裁", "公证", "鉴定", "评估", "拍卖", "变卖", "查封", "扣押", "冻结",
    "逾期", "违约", "补偿", "赔付", "垫付", "代付", "转账", "汇款", "存款", "取款", "贷款", "出资", "入股",
    "分红", "投资", "经营", "管理", "使用", "占有", "侵占", "盗窃", "诈骗", "贪污", "受贿", "行贿", "走私",
    "贩卖", "运输", "制造", "持有", "窝藏", "包庇", "妨害", "阻碍", "扰乱", "聚众", "故意", "过失", "明知",
    "承担", "负有", "享有", "行使", "放弃", "声明", "离职", "就职", "入职", "签约", "解约", "续约", "履约",
    "认可", "租用", "借用", "占用", "挪用", "代持", "持股", "兼职", "受雇", "雇佣", "辞退", "解聘", "调岗",
    # v8.15.16 收口：名字尾字与动词首字撞车的高频词（“王小明明确表示”不得回退成二字名）
    "明知", "明确", "明示", "明显",
)
_VERB_HEAD = tuple(sorted(_VERB_HEAD, key=len, reverse=True))
_PUNCT = frozenset("，。；：、！？）】》”\"' \t\n\r（(【《“‘")

# ── 住址（v8.15.2：六类字段＋空格写法＋右边界，先字段后弱锚，不吞字段字也不吞后句）──
_ADDR_FIELD_RE = re.compile(
    r"(?P<f>家庭住址|户籍所在地|经常居住地|现住地址|送达地址|现住址|住所地|居住地|户籍地|住址|住所)"
    r"(?P<b>\*{0,2})(?P<s>[：:]?[ \t　]*)(?P<v>[\u4e00-\u9fff0-9A-Za-z]{2,60})")
# “住山东省烟台市…”弱锚：排除住址／住所／住房／住院／住宿等词头
_ADDR_WEAK = re.compile(r"住(?!址|所|房|宅|院|宿|户|店)(?:于|在)?(?P<v>[\u4e00-\u9fff0-9]{3,60})(?=[，。；、）】！？\s]|$)")
_ADDR_MARK = ("省", "市", "区", "县", "镇", "乡", "路", "街", "巷", "道", "号", "村", "苑", "园")
# 强地址形（v8.15.2 WB P2-1）：无冒号写法必须给出结构化地址特征，
# 只靠单个“区／市／号”字会误伤“住址证明由社区出具”。
_ADDR_SHAPE = re.compile(
    r"(?:省|自治区).{0,12}?(?:市|州|盟)"
    r"|(?:市|州|盟).{0,12}?(?:区|县|旗)"
    r"|(?:路|街|巷|大道|大街|胡同|里弄).{0,10}?(?:\d|号)"
    r"|(?:\d+\s*(?:号|室|楼|栋|单元|层|组|院))"
    r"|(?:小区|大厦|公寓|花园|家园|新村|社区\d)")
# 地址值右边界（v8.15.2 WB P1-2）：遇到角色词／续述动词即停，最长 30 字，
# 防止“原告住址：…8号被告答辩称不服。”把后半句连人带话吃进掩码（不可逆入口下等于毁稿）。
_ADDR_STOP = ("原告", "被告", "第三人", "证人", "鉴定人", "上诉人", "被上诉人", "申请人", "被申请人",
              "委托人", "代理人", "辩护人", "当事人", "现住", "现居", "居住于", "答辩", "辩称", "不服",
              "主张", "上诉", "起诉", "另查明", "经查", "本院", "故", "遂")
_ADDR_MAXLEN = 30
_ADDR_SKIP = frozenset(("同上", "同前", "同左", "见上", "见附件", "详见", "如上", "如下", "不详", "不适用",
                        "无", "待定", "未知", "不明", "另议", "暂缺", "未提供", "待补充", "以下同", "另定",
                        # v8.15.2 负样本词：字段名后接的不是地址值
                        "证明", "变更", "信息", "登记", "确认书", "不详述", "已迁移", "待核实"))


def _addr_value(raw):
    """住址值守值裁剪（v8.15.3）：先按角色词／续述词截右边界；超长**整段遮**，绝不硬截留残尾。

    v8.15.2 的写法是 v[:min(cut, _ADDR_MAXLEN)]——超长地址直接截前 30 字，门牌尾部原样留在
    掩码之后（WB P1-1：12 层 1208 室被截成 208 室）。本版改为：超过上限不切，整段返回，
    由调用侧整段掩码；宁可多遮，不留可定位到户的残片。
    """
    v = raw or ""
    cut = len(v)
    for st in _ADDR_STOP:
        p = v.find(st)
        if 0 < p < cut:
            cut = p
    return v[:cut]

# 不能当姓名的词：住址类字段名与角色词（防“被告住址：…”把“住址”当成人名）
_ADDR_WORDS = frozenset(("住址", "住所", "住所地", "户籍地", "户籍所在地", "居住地", "现住址", "现住地址",
                         "送达地址", "家庭住址", "经常居住地"))
_ROLE_WORDS = frozenset("原告 被告 第三人 证人 鉴定人 上诉人 被上诉人 申请人 被申请人 委托人 代理人 辩护人 当事人".split())

# 代词 / 占位符 / 非姓名词：命中不掩码（防把“本人”“双方”“某某”等当姓名）
_NAME_BAN = frozenset("应将该均都还又再就即已未不因对为是有由按依经曾亦且并则而各本该其的了在于与及等或被向给替")
# 姓名第 2 字起出现上述功能字，说明这不是姓名而是“单位应／解除后”这类普通词（v8.15.2 加固）
_CTX_SKIP = {"本人", "双方", "对方", "本方", "他方", "无", "待定", "未知", "不明", "佚名",
             "某某", "若干", "多人", "一人", "全权", "特别", "一般", "见下", "同上", "如上",
             "以下简称", "以下同", "原告方", "被告方", "其他", "详见", "如附件",
             # v8.15.0：法律文书高频状态语，防止被当人名抹掉
             "不适用", "无异议", "不详", "另议", "待补充", "同前", "未到庭", "缺席", "已故", "推定",
             "下同", "同左", "见附件", "见前述", "暂缺", "拒签", "未签字", "同意调解", "暂无", "另定",
             "不详述", "未确定", "不明确", "另行", "另案", "同上所述", "见上", "如前", "如前述", "另有约定",
             "未提供", "未提交", "未签署", "未出庭", "不到的", "已死亡", "已注销", "已吊销", "存续", "注销",
             # v8.15.2：以姓氏用字开头的法律高频词——不加姓氏校验的反向保护，防“原告解除合同”被当成人名“解除”
             "解除", "申请", "申报", "变更", "管理", "经营", "承包", "租赁", "购买", "出售", "支付", "投资",
             "使用", "占有", "承担", "放弃", "行使", "享有", "签署", "签订", "订立", "退还", "返还", "补偿",
             "催告", "通知", "送达", "登记", "备案", "清算", "解散", "破产", "鉴定", "评估", "拍卖", "变卖",
             "查封", "扣押", "冻结", "运输", "制造", "持有", "窝藏", "包庇", "诈骗", "贪污", "受贿", "行贿",
             "走私", "贩卖", "陈述", "说明", "要求", "主张", "提出", "提交", "单位", "项目", "董事", "程序",
             "全部", "双方", "司法", "国家", "文件", "利息", "关系", "相关", "查询", "权利", "公开", "包括",
             "应当", "经济", "房屋", "万元", "金额", "余额", "成立", "范围", "章程", "时间", "方式", "方法",
             "方案", "成本", "施行", "实施", "严重", "明确", "计算", "和解", "约定", "违约金", "保证金"}


def _is_cjk(ch):
    return "\u4e00" <= ch <= "\u9fff"
# 判据从此不再依赖 _VERB_HEAD 白名单——白名单外动词（驾车／摔倒／诉称／证言）同样成立。
# 表内刻意**不含**数字、虚词（的了在与）、单字动词（称说诉告辩问答求请）与身体动作字，
# 以免“李四称”“孙七诉”把动词吞进姓名；“和”单列，遇后接姓氏按连词处理。
# 以姓氏字开头、但整词是副词/代词的高频误伤词（ZP P0-8“马上申请仲裁”）
_NOT_NAME = frozenset(("马上", "立即", "当即", "立刻", "下次", "本次", "上次", "双方", "对方", "本人",
                       "的确", "目前", "日前", "近日", "上述", "其中", "其余", "另有", "相关", "有关",
                       "全部", "部分", "一方", "他方", "相对", "未经", "尚未"))
# v8.15.4 判据反向（WB P0-1）：第三字默认算名字，只有落在排除表才判二字名。
_GIVEN_EXCLUDE = frozenset(
    "称说诉述告辩问答求请主张提出提交要求履行违约赔偿支付返还解除撤销起诉申请执行"
    "审理判决裁定驳回支持采纳认定查表示陈述承认否认异议抗辩复议控告举报"
    "登驾驶乘坐行走跑抓打杀抢偷骗伪造变造隐瞒欺骗拖欠盖章收款通知承诺受让出租备案投诉信访"
    "一二三四五六七八九十百千万"
)
# v8.15.16 收口（DB P1-1 尾字裁尾）：明/光 这类高频名字尾字原本被“查明／……”整词连带排除，
#   导致“被告王小明到庭”→“****明到庭”漏遮一字。改为**按词排除**而非按字排除：
#   只有当第三字连同下一字构成“明知／明确／明示／明显”这类动词时，才判二字名。
_GIVEN_COMPOUND_EXCLUDE = ("明知", "明确", "明示", "明显")
_THIRD_SOFT = frozenset("因在与为是就即已未将")
_SOFT_STOP = frozenset("故此而则以所并或但且")
# "和"作连词时才不吞尾字：后接这些当事人/程序词首字，说明"和"是连词而非名字用字
_PARTY_HEAD = frozenset("被原上下第申再案本该当")


def _rest_kind(text, j):
    """姓名结束位置 j 之后是什么：end（标点/行尾）、func（虚词）、verb（动词/状态）、''（不成立）。"""
    if j >= len(text):
        return "end"
    c = text[j]
    if c in _PUNCT or c.isspace():
        return "end"
    if c in _FUNC_TAIL:
        return "func"
    for v in _VERB_HEAD:
        if text.startswith(v, j):
            return "verb"
    return ""


def _pick_name_len(text, i):
    """从 i 起取姓名长度（0＝此处不是姓名）。

    v8.15.2 核心改造（ST N-1／WB P1-1／DX N1／DB P1-1 P1-2 同源）：
    先做**姓氏校验**——候选首字必须落在单姓表 `_SURNAME1`，或前两字落在复姓表 `_COMPOUND`；
    不是姓氏即判此处不是姓名。这一条把判据从“白名单动词驱动”改为“姓氏锚定”，
    一次性解决两个方向的错：
      ① **该遮不遮**（v8.15.1 漏脱）：姓名后接任意法律动词都成立，不再要求动词在表内；
         “孙丽履行”“陈文和撤诉”“李四辩称”“孙七出庭”“周红梅驾驶”均可识别。
      ② **不该遮却遮**（v8.15.1 误伤）：主张／提交／要求／辩称／说明首字非姓，
         不再被判为人名，“原告主张赔偿”不再变成“原告****赔偿”。
    长度仍按三级判定（长候选后接标点 → 长候选后接动词/虚词 → 取最长），不裁尾；
    长短候选都判不出时返回 0（保持“判不出就不遮”的保守行为，不静默取短，
    以免“单位／项目／程序／解除”这类姓氏开头的普通词被误遮）。
    """
    if i >= len(text) or not _is_cjk(text[i]):
        return 0
    # ① 姓氏锚定（v8.15.2 保留）：非姓氏首字一律不是姓名
    if text[i:i + 2] in _COMPOUND:
        if i + 4 <= len(text) and all(_is_cjk(c) for c in text[i:i + 4]) \
                and text[i + 3] not in _GIVEN_EXCLUDE and not any(c in _NAME_BAN for c in text[i + 2:i + 4]) \
                and text[i + 3:i + 5] not in _GIVEN_COMPOUND_EXCLUDE and _rest_kind(text, i + 3) != "verb":
            L = 4
        elif i + 3 <= len(text) and all(_is_cjk(c) for c in text[i:i + 3]) and text[i + 2] not in _NAME_BAN:
            L = 3
        else:
            return 0
    elif text[i] in _SURNAME1:
        # ② 名字用字判据（v8.15.3 根治点）：第三字在名字用字表 → 三字名，否则二字名。
        #    不再要求“后接白名单动词”，白名单外动词（驾车／摔倒／诉称／证言／点头）同样成立；
        #    同时二字名不会把紧随的动词吞进来（李四称 → 李四｜称，不是 李四称）。
        if i + 2 > len(text) or not _is_cjk(text[i + 1]):
            return 0
        L = 2
        if i + 3 <= len(text) and _is_cjk(text[i + 2]):
            _c3 = text[i + 2]
            if _c3 in _THIRD_SOFT:
                _nx = text[i + 3] if i + 3 < len(text) else ""
                if _nx and _is_cjk(_nx) and _nx not in _FUNC_TAIL and _nx not in _SOFT_STOP \
                        and _nx not in _PUNCT and not (_c3 == "和" and _nx in _SURNAME1) \
                        and _rest_kind(text, i + 3) == "":
                    L = 3
            elif _c3 == "和" and i + 3 < len(text) and text[i + 3] in _PARTY_HEAD:
                L = 2   # "和"后接当事人词 = 连词，不吞尾字
            elif _c3 not in _GIVEN_EXCLUDE and _c3 not in _NAME_BAN \
                    and text[i + 2:i + 4] not in _GIVEN_COMPOUND_EXCLUDE:
                L = 3
    else:
        return 0
    seg = text[i:i + L]
    if len(seg) < 2 or not all(_is_cjk(c) for c in seg):
        return 0
    if any(c in _NAME_BAN for c in seg[1:-1]):
        return 0
    if seg in _CTX_SKIP or seg in _NOT_NAME or seg in _ADDR_WORDS or seg in _ROLE_WORDS:
        return 0
    # ③ 边界回调：三字名之后仍紧跟名字用字、且后接无定界信号 → 可能是四字名，回退二字名防吞
    j = i + L
    if L == 3 and j < len(text) and _is_cjk(text[j]) and text[j] not in _GIVEN_EXCLUDE \
            and text[j] not in _FUNC_TAIL and _rest_kind(text, j) == "":
        L = 2
    return L


def _name_spans(text):
    """角色锚定的姓名跨度：[(start, end, '姓名')]，含冒号、粗体星号与“为/系”连接成分。"""
    out = []
    for m in _ROLE_RE.finditer(text):
        j = m.end()
        while j < len(text) and text[j] in "*＊ 　":
            j += 1
        if j < len(text) and text[j] in "：:":
            j += 1
            while j < len(text) and text[j] in " 　":
                j += 1
        else:
            for c in _CONN:
                if text.startswith(c, j):
                    j += len(c)
                    break
        L = _pick_name_len(text, j)
        if not L:
            continue
        val = text[j:j + L]
        if val in _CTX_SKIP or val in _ADDR_WORDS or val in _ROLE_WORDS:
            continue
        out.append((j, j + L, "姓名"))
    return out


def _addr_spans(text):
    """住址跨度：字段形态（含无冒号、含空格）优先，弱锚“住＋行政区划”补位；值在跨度内，字段名保留。

    v8.15.2 三处收紧（WB P1-2／WB P2-1／DX N2）：
      ① 右边界——值遇角色词／续述动词即停、最长 30 字，不再吞掉后半句；
      ② 强地址形——无冒号写法必须命中 `_ADDR_SHAPE`，“住址证明由社区出具”不再被误遮；
      ③ 连接词与空格——字段名后允许空白，值前的“在／为／是”不计入地址。
    """
    out = []
    taken = []
    for m in _ADDR_FIELD_RE.finditer(text):
        raw = m.group("v")
        lead = len(raw) - len(raw.lstrip("在为是系"))     # 去掉“户籍地在山东…”的连接词
        v = _addr_value(raw[lead:])
        if not v or v in _ADDR_SKIP:
            continue
        if not m.group("s"):                              # 无冒号：须是强地址形（≥4 字且结构化）
            if len(v) < 4 or not _ADDR_SHAPE.search(v):
                continue
        a = m.start("v") + lead
        out.append((a, a + len(v), "住址"))
        taken.append((m.start(), a + len(v)))
    for m in _ADDR_WEAK.finditer(text):
        a, b = m.start(), m.end()
        if any(not (b <= x or a >= y) for x, y in taken):
            continue
        v = m.group("v")
        if not any(k in v for k in _ADDR_MARK):
            continue
        out.append((m.start("v"), m.end("v"), "住址"))
    return out


def _pii_spans(text):
    """单一跨度引擎（v8.15.1）：返回 [(start, end, kind)]，三入口共用。

    顺序：结构化 → 案号 → 住址（字段→弱锚）→ 姓名（角色锚定）。数值跨度只取“值”部分，
    字段名、角色名与冒号一律保留，便于人读与还原。
    """
    spans = []
    for pat, kind in [(p, n) for p, n in PII_PATTERNS]:
        for m in re.finditer(pat, text):
            spans.append((m.start(), m.end(), kind))
    for m in _CASE_RE.finditer(text):
        spans.append((m.start(), m.end(), "案号"))
    spans.extend(_addr_spans(text))
    spans.extend(_name_spans(text))
    spans.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    kept = []
    for a, b, k in spans:                          # 去重叠：位置在前、跨度更长者优先
        if b <= a:
            continue
        if any(not (b <= x or a >= y) for x, y, _ in kept):
            continue
        kept.append((a, b, k))
    kept.sort()
    return kept


def _apply_spans(text, repl):
    """按跨度重建文本；repl(kind, value) 返回替换串。"""
    out, last = [], 0
    for a, b, k in _pii_spans(text):
        out.append(text[last:a])
        out.append(repl(k, text[a:b]))
        last = b
    out.append(text[last:])
    return "".join(out)


def pii_scan(text):
    """PII 扫描：命中完整个人信息返回命中类型列表；未命中返回空列表。"""
    return [name for pat, name in PII_PATTERNS if re.search(pat, text)]


def pii_count(text):
    """统计各类结构化 PII 命中次数（v5.3.0 D27：脱敏行为可见化，输出、导出前打印统计）。

    v8.10.1 修双计：按 PII_PATTERNS 顺序消费命中区间——同一串只计一次、优先归类为身份证号。
    """
    rest = text
    out = {}
    for pat, name in PII_PATTERNS:
        hits = list(re.finditer(pat, rest))
        out[name] = len(hits)
        for m in reversed(hits):  # 自后向前等长空白占位：消除已计串，保持其余模式偏移有效
            rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
    return out


def pii_mask(text):
    """身份证（18 位）/ 手机号（11 位）/ 银行账户（16-19 位）整体替换为 ****。"""
    return _MASK_RE2.sub("****", _MASK_RE.sub("****", text))


def has_pii(text):
    """是否含结构化 PII（快捷判断，不统计类型）。"""
    return bool(pii_scan(text))


def pii_ctx_scan(text):
    """上下文锚定非结构化 PII 扫描：返回命中类型列表（案号、住址、姓名）。"""
    return sorted({k for _, _, k in _pii_spans(text)})


def pii_ctx_count(text):
    """上下文锚定非结构化 PII 计数：与掩码同源（v8.15.1 修“已掩码却报 0 处”）。"""
    out = {}
    for _, _, k in _pii_spans(text):
        out[k] = out.get(k, 0) + 1
    return out


def pii_ctx_mask(text):
    """上下文锚定非结构化 PII 掩码：案号、住址、姓名 → ****（字段名与角色名保留）。"""
    return _apply_spans(text, lambda _k, _v: "****")


MASK_TOKEN = "****"            # 标准脱敏记号（数据层统一口径，v5.3.0）
MASK_TOKEN_MD = "＊＊＊＊"       # markdown 安全等价记号：半角 **** 会被 markdown 粗体解析吞掉
                               # （2026-09-26 端到端实测发现：docx 产物里 **** 消失、无法看出已脱敏）


def pii_mask_all(text):
    """输出侧统一脱敏入口：与上下文入口同源，保证三入口对同一句输出等价。"""
    return pii_ctx_mask(text)


def markdown_safe(text):
    """把脱敏记号转为 markdown 安全形态（供 md→docx 等 markdown 渲染路径调用）。

    保留可见记号：半角 **** 在 markdown 中是粗体定界符，渲染后会被吞掉（原 v5.3.0 口径
    在 docx 产物中即存在此现象）；全角 ＊＊＊＊ 不是 markdown 定界符，可原样显示。
    """
    return text.replace(MASK_TOKEN, MASK_TOKEN_MD)


# ── 可逆脱敏网关（v8.14.16：上传即脱敏＋输出还原，通用规则 §45）──
#   与上方 pii_mask_all 的不可逆打码互补：本网关产出占位符文本＋映射表，
#   模型全程只见占位符，交付物返回前一键还原真实信息。
_MASK_STATS = {}
# 进程内已用映射（v8.15.2 ST N-3／WB P2-2）：纯 API 连续调用不落盘也能续编，
# 不写任何磁盘路径（保持 allowed_dirs 白名单不变）。
_PROC_MAP = {}


def _replace_bounded(text, val, ph):
    """按右侧词边界替换（v8.15.2 DB P3-3）：val 后面紧跟汉字且该汉字既非虚词、
    也不构成动词时，视为更长词的一部分，不替换。

    修“王芳华 → 【姓名1】华”：姓名“王芳”落在“王芳华”里不再被切一段；
    而“王芳到庭”“王芳未到庭”仍正常换成占位符。
    """
    if not val:
        return text
    out, i = [], 0
    while True:
        j = text.find(val, i)
        if j < 0:
            break
        e = j + len(val)
        rb = text[e] if e < len(text) else ""
        ok_right = (not rb) or (not _is_cjk(rb)) or (rb in _FUNC_TAIL) \
            or any(text.startswith(v, e) for v in _VERB_HEAD)
        if ok_right:
            out.append(text[i:j])
            out.append(ph)
            i = e
        else:
            out.append(text[i:e])
            i = e
    out.append(text[i:])
    return "".join(out)


def mask_report():
    """返回最近一次 mask 的各类别命中数，供 CLI 与自检提示未覆盖类别。"""
    return dict(_MASK_STATS)


def mask_reversible(text, names=None, base_map=None):
    """上传即脱敏：返回（占位符文本, 映射表）。

    映射表形如 {"【姓名1】": "张三", "【手机1】": "13800001111"}；
    同一原值只发一个占位符（保证同一主体全篇一致，不破坏检索与归纳）。
    base_map 省略时自动读取默认映射表（v8.15.1 修 API 路径撞号：CLI 与进程内调用同口径）。
    """
    if base_map is None:
        base_map = _autoload_map()
        if not base_map:
            base_map = dict(_PROC_MAP)          # v8.15.2：磁盘无表时用进程内累计续编
        _use_proc = True
    else:
        _use_proc = False
    mapping, rev, counters = {}, {}, {}
    for _k0, _v0 in (base_map or {}).items():
        _m0 = re.match(r"【([^0-9】]+)(\d+)】", _k0)
        if _m0:
            _c = _m0.group(1)
            counters[_c] = max(counters.get(_c, 0), int(_m0.group(2)))
        rev[_v0] = _k0

    def tok(kind, val):
        if val in rev:
            _t0 = rev[val]
            mapping[_t0] = val      # v8.15.2：复用 base_map 中的占位符时回填本轮映射，否则 restore 缺键
            return _t0
        counters[kind] = counters.get(kind, 0) + 1
        t = "【%s%d】" % (kind, counters[kind])
        mapping[t] = val
        rev[val] = t
        return t

    for nm in (names or []):
        nm = (nm or "").strip()
        if not nm or nm not in text:
            continue
        # v8.15.2：先确认确有“可替换处”再发占位符，避免“王芳华”未被替换却白占一个号（编号错位）
        _probe = _replace_bounded(text, nm, "\x00")
        if _probe != text:
            text = _probe.replace("\x00", tok("姓名", nm))

    _KIND = {"身份证号": "身份证", "手机号": "手机", "银行账户": "银行账户", "邮箱": "邮箱",
             "车牌号": "车牌", "案号": "案号", "住址": "住址", "姓名": "姓名"}
    out = _apply_spans(text, lambda k, v: tok(_KIND.get(k, k), v))
    # v8.14.19 全篇补替换：同值两现时，后续出现不再漏网
    # v8.15.2：替换改为带右侧词边界（DB P3-3），不再把“王芳华”切成“【姓名1】华”
    for _ph, _val in sorted(mapping.items(), key=lambda x: -len(x[1])):
        if len(_val) >= 2 and _val in out:
            out = _replace_bounded(out, _val, _ph)
    if _use_proc:                                # v8.15.2：记进程内已用映射，供下一次隐式调用续编
        _PROC_MAP.update(mapping)
    _MASK_STATS.clear()
    for _ph, _val in mapping.items():
        _k = re.match(r"【([^0-9】]+)", _ph)
        if _k:
            _MASK_STATS[_k.group(1)] = _MASK_STATS.get(_k.group(1), 0) + 1
    return out, mapping


def restore_reversible(text, mapping):
    """输出一刹那还原：按映射表把占位符换回真实信息（长键优先，防前缀互吞）。"""
    for t in sorted(mapping, key=len, reverse=True):
        text = text.replace(t, mapping[t])
    return text


def save_map(mapping, path):
    import io
    import json
    import os
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    old = {}
    if os.path.exists(path):
        try:
            old = (json.load(io.open(path, encoding="utf-8")) or {}).get("tokens", {}) or {}
        except Exception:
            old = {}
    merged = dict(old)
    merged.update(mapping)
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump({"schema": "legal-pii-map/1", "tokens": merged}, f, ensure_ascii=False, indent=1)
    return path


def load_map(path):
    import io
    import json
    with io.open(path, encoding="utf-8") as f:
        return (json.load(f) or {}).get("tokens", {})


def _autoload_map():
    """v8.15.1：进程内调用未显式传 base_map 时，自动读取默认映射表续编。

    根因（ST N-3）：CLI 传 map、API 不传即从 1 起编，多份材料首份映射被顶。
    这里只读不写，路径不存在则返回空表（行为同旧版，不改变首次调用结果）。
    """
    import os
    for p in (os.path.join(".legal_pii", "map.json"), os.path.join(os.getcwd(), ".legal_pii", "map.json")):
        try:
            if os.path.exists(p):
                return load_map(p)
        except Exception:
            pass
    return {}


if __name__ == "__main__":
    import argparse
    import io
    import os
    import sys
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description="PII 可逆脱敏网关：上传即脱敏，输出即还原（通用规则 §45）")
    ap.add_argument("--mask", metavar="PATH", help="上传材料：脱敏为占位符文本")
    ap.add_argument("--restore", metavar="PATH", help="交付物：按映射表还原真实信息")
    ap.add_argument("--map", metavar="PATH", default=os.path.join(".legal_pii", "map.json"),
                    help="映射表路径（默认 .legal_pii/map.json，只留本机工作区）")
    ap.add_argument("--out", metavar="PATH", help="输出文件（默认覆盖输入并另存 .masked/.restored 副本）")
    ap.add_argument("--names", default="", help="补充姓名清单，逗号分隔")
    a = ap.parse_args()
    if not a.mask and not a.restore:
        print(__doc__)
        sys.exit(0)
    if a.mask:
        src = a.mask
        text = io.open(src, encoding="utf-8", errors="replace").read()
        _base = {}
        _mp_path = a.map or ".legal_pii/map.json"
        try:
            if os.path.exists(_mp_path):
                _base = load_map(_mp_path)
        except Exception:
            _base = {}
        masked, mp = mask_reversible(text, [x for x in a.names.split(",") if x.strip()], base_map=_base)
        save_map(mp, a.map)
        dst = a.out or (os.path.splitext(src)[0] + ".masked.md")
        io.open(dst, "w", encoding="utf-8").write(masked)
        _rep = mask_report()
        _miss = [k for k in ("姓名", "住址") if not _rep.get(k)]
        if _miss:
            sys.stderr.write("提示：本段未命中%s类，脱敏可能不完整，请人工复核\n" % "、".join(_miss))
        print("已脱敏 %s → %s（占位符 %d 个，映射表 %s）" % (src, dst, len(mp), a.map))
        print("提示：映射表只留本机，禁入包体／禁上传／禁写记忆；交付前用 --restore 还原。")
    if a.restore:
        src = a.restore
        text = io.open(src, encoding="utf-8", errors="replace").read()
        mp = load_map(a.map)
        if not mp:
            print("ERROR: 映射表为空或不存在：%s" % a.map)
            sys.exit(2)
        dst = a.out or (os.path.splitext(src)[0] + ".restored.md")
        io.open(dst, "w", encoding="utf-8").write(restore_reversible(text, mp))
        print("已还原 %s → %s（还原占位符 %d 个）" % (src, dst, len(mp)))
