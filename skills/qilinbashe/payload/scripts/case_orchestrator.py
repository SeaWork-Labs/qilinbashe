#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""case_orchestrator.py — 多件协同编排引擎（v8.15.6）

一个真实案子常横跨多个深挖件。本引擎负责四件事：
  1. profile  从对话文本抽案件画像（纯规则，零 LLM、零联网）
  2. plan     按案由出件组合计划（主件＋辅件＋顺序＋触发条件）
  3. mount    批量取件，落 ~/.legal-skills/deep_workspace/
  4. state    案件状态读写，支持跨轮次续接

存储：~/.legal-skills/cases/<case_id>/{profile.json,state.json,outputs/}
规则：references/案件画像与件组合规则.md（本文件 RULES 为其机读镜像，两处须同步）

设计约束：零第三方依赖（仅标准库）；不替代用户做实体判断；当事人只存化名。

用法：
  python scripts/case_orchestrator.py profile "我要离婚，房子婚后买的写他名字，值120万"
  python scripts/case_orchestrator.py plan 离婚纠纷
  python scripts/case_orchestrator.py mount 离婚纠纷 --case 20261120-001
  python scripts/case_orchestrator.py state 20261120-001 --show
  python scripts/case_orchestrator.py state 20261120-001 --set handoff.房产评估值=1200000
  python scripts/case_orchestrator.py resume 20261120-001
"""
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.dont_write_bytecode = True

HOME = os.path.join(os.path.expanduser("~"), ".legal-skills")
CASES = os.path.join(HOME, "cases")
WS = os.path.join(HOME, "deep_workspace")
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)

# ── 件组合规则（与 references/案件画像与件组合规则.md 第三节一一对应）──────
RULES = [
    {"族": "离婚", "关键词": ["离婚", "感情破裂", "抚养权", "抚养费", "彩礼", "夫妻共同财产", "过不下去", "感情不和", "出轨", "外遇", "小三", "孩子归谁", "孩子跟谁", "房子怎么分", "净身出户", "打我", "家暴", "分居", "不同意离婚", "离婚协议", "要离婚"],
     "主件": "离婚纠纷", "辅件": ["婚姻家事诉讼", "彩礼", "财产调查与管理"],
     "触发": {"婚姻家事诉讼": ["房产", "房子", "房", "财产", "分割", "债务", "存款", "股权"],
              "彩礼": ["彩礼", "聘礼", "三金"],
              "财产调查与管理": ["隐匿", "转移", "查不到", "不知情", "不知道", "不清楚", "藏"]}},
    {"族": "继承", "关键词": ["继承", "遗产", "遗嘱", "法定继承", "遗赠", "去世", "老人走了", "遗产怎么分", "房子留给", "不给我分", "兄弟争", "子女分", "父母留下"],
     "主件": "继承纠纷", "辅件": ["婚姻家事诉讼", "财产调查与管理"],
     "触发": {"婚姻家事诉讼": ["夫妻共同财产", "配偶"], "财产调查与管理": ["隐匿", "转移", "查不到"]}},
    {"族": "劳动争议", "关键词": ["劳动仲裁", "违法解除", "经济补偿", "赔偿金", "加班费", "未签合同", "双倍工资", "被辞退", "开除", "不干了", "老板不给钱", "欠工资", "加班不给钱", "社保没交", "没给我交", "试用期", "调岗", "降薪", "辞退", "离职"],
     "主件": "劳动关系认定与经济补偿计算", "辅件": ["劳动争议证据体系", "劳动争议", "用人单位劳动合规"],
     "触发": {"劳动争议证据体系": ["证据", "考勤", "工资条", "打卡", "违法解除", "工作年限", "干了", "工资"],
              "劳动争议": ["仲裁", "申请仲裁", "裁决"],
              "用人单位劳动合规": ["合规", "制度", "规章", "没交社保", "未缴社保"]}},
    {"族": "工伤", "关键词": ["工伤", "伤残", "职业病", "停工留薪", "干活受伤", "上班受伤", "工地受伤", "手指断了", "摔伤", "受伤了", "工伤认定"],
     "主件": "工伤赔偿", "辅件": ["劳动关系认定与经济补偿计算", "用人单位劳动合规"],
     "触发": {"劳动关系认定与经济补偿计算": ["没签合同", "劳动关系", "认定"],
              "用人单位劳动合规": ["未参保", "没交社保"]}},
    {"族": "交通事故", "关键词": ["交通事故", "车祸", "伤残等级", "交强险", "肇事", "撞车", "被撞", "肇事逃逸", "保险不赔", "酒驾", "追尾", "撞人"],
     "主件": "交通事故", "辅件": ["人身损害赔偿计算器", "保险"],
     "触发": {"人身损害赔偿计算器": ["赔偿", "多少钱", "计算", "伤残", "误工", "护理"],
              "保险": ["保险", "交强险", "理赔", "商业险"]}},
    {"族": "买卖租赁", "关键词": ["买卖合同", "房屋买卖", "租房", "租赁", "押金", "违约金", "质量异议", "买了东西不能用", "设备坏了", "货不对版", "不发货", "不付款", "尾款", "质量不行", "退货", "验收不合格", "修不好", "装了不能用", "押金不退", "房东不退", "供货", "采购", "买的东西", "不合格", "不能正常使用"],
     "主件": "买卖合同", "辅件": ["合同审查", "利息与违约金计算器"],
     "触发": {"合同审查": ["条款", "审查", "合同文本"], "利息与违约金计算器": ["违约金", "逾期", "利息"]}},
    {"族": "借贷", "关键词": ["借款", "借贷", "欠钱", "欠我", "借我", "借了我", "利息", "担保", "保证人", "夫妻共同债务", "借钱不还", "欠钱不还", "到期不还", "打借条", "有借条", "借条", "高利贷", "要不回来", "微信借钱", "转账给他"],
     "主件": "民间借贷", "辅件": ["保证合同", "利息与违约金计算器"],
     "触发": {"保证合同": ["担保", "保证人", "连带"], "利息与违约金计算器": ["利息", "违约金", "LPR"]}},
    {"族": "建设工程", "关键词": ["建设工程", "工程款", "施工", "竣工", "结算", "优先受偿", "包工头", "施工方", "甲方不结算", "工地", "工程款要不回", "农民工", "挂靠"],
     "主件": "建设工程", "辅件": ["合同审查", "利息与违约金计算器", "保全决策"],
     "触发": {"合同审查": ["条款", "合同"], "利息与违约金计算器": ["利息", "违约金"],
              "保全决策": ["保全", "查封", "冻结"]}},
    {"族": "股权", "关键词": ["股权转让", "股东", "出资", "优先购买权", "股权", "合伙人", "退股", "股份", "股东会", "公司股份", "入股"],
     "主件": "股权转让", "辅件": ["公司治理合规", "法律尽职调查"],
     "触发": {"公司治理合规": ["决议", "章程", "董事会"], "法律尽职调查": ["尽调", "背景", "工商"]}},
    {"族": "破产", "关键词": ["破产", "清算", "重整", "和解", "债权申报", "管理人", "公司倒闭", "资不抵债", "还不上了", "债权人会议", "破产了"],
     "主件": "破产申请", "辅件": ["债权申报与审查", "债权人会议", "管理人工作"],
     "触发": {"债权申报与审查": ["申报", "债权"], "债权人会议": ["会议", "表决"],
              "管理人工作": ["管理人", "接管"]}},
    {"族": "刑事辩护", "关键词": ["刑事", "辩护", "取保", "批捕", "无罪", "量刑", "被抓", "拘留", "坐牢", "判几年", "缓刑", "认罪认罚", "看守所", "公安局", "检察院", "刑拘", "逮了"],
     "主件": "一审刑事辩护", "辅件": ["刑事案件深度分析专项", "事实时间线与资金流水分析", "特殊程序专项"],
     "触发": {"刑事案件深度分析专项": ["分析", "全案"], "事实时间线与资金流水分析": ["流水", "时间线", "资金"],
              "特殊程序专项": ["强制医疗", "再审", "速裁", "缺席"]}},
    {"族": "执行", "关键词": ["执行", "强制执行", "老赖", "查封", "拍卖", "执行异议", "赢了不给钱", "判决不执行", "执行不到", "转移财产", "不给钱", "欠钱不给"],
     "主件": "执行申请", "辅件": ["执行措施与强制手段", "执行异议与救济", "执行和解与终结"],
     "触发": {"执行措施与强制手段": ["查封", "冻结", "拍卖", "扣划", "老赖", "不还钱"],
              "执行异议与救济": ["异议", "复议", "案外人"], "执行和解与终结": ["和解", "终结"]}},
    {"族": "知识产权", "关键词": ["专利", "商标", "著作权", "侵权", "抄袭", "盗版", "被抄袭", "仿冒", "商标被抢注", "专利被侵", "抄袭我"],
     "主件": "专利侵权", "辅件": ["知识产权诉讼", "知识产权合规与申请"],
     "触发": {"知识产权诉讼": ["起诉", "诉讼", "赔偿"], "知识产权合规与申请": ["申请", "注册", "布局"]}},
    {"族": "行政诉讼", "关键词": ["行政", "复议", "行政处罚", "政府信息", "信息公开", "民告官", "罚款不服", "拆违", "征收", "政府不作为", "告政府"],
     "主件": "行政复议", "辅件": ["行政诉讼立案", "政府信息公开"],
     "触发": {"行政诉讼立案": ["起诉", "立案", "诉讼"], "政府信息公开": ["信息公开", "申请公开"]}},
    {"族": "商事仲裁", "关键词": ["仲裁", "仲裁委", "仲裁员", "组庭", "撤销裁决", "约定了仲裁", "仲裁裁决", "仲裁庭"],
     "主件": "商事仲裁", "辅件": ["仲裁保全专项", "仲裁员组庭策略", "仲裁裁决执行撤销"],
     "触发": {"仲裁保全专项": ["保全", "查封"], "仲裁员组庭策略": ["仲裁员", "组庭", "回避"],
              "仲裁裁决执行撤销": ["撤销", "不予执行"]}},
]


# ── 件级口语映射（v8.15.7 内联，精简版）
VERN_MAP = json.loads('{"破产清算":{"词":["公司倒闭","资不抵债","破产清算"],"核":["倒闭"]},"重整程序":{"词":["公司想救活","重整计划"],"核":["重整"]},"破产和解程序":{"词":["破产和解"],"核":["破产和解"]},"破产法律分析":{"词":["破产怎么办"],"核":["破产"]},"破产文书生成":{"词":["破产材料"],"核":["债权申报材料"]},"借款合同":{"词":["借钱不还","借条","高利贷","欠钱不还"],"核":["借条"]},"证据三性质证":{"词":["证据能不能用","对方证据是假的","质证"],"核":["质证"]},"通用证据体系引擎":{"词":["证据怎么准备","要什么证据"],"核":["举证"]},"语音证据处理":{"词":["录音能不能用","偷录","通话录音"],"核":["录音"]},"财产调查与线索收集专项":{"词":["对方财产怎么查","转移财产"],"核":["查不到"]},"著作权":{"词":["文章被抄","图片被盗用","抄袭"],"核":["抄"]},"商标侵权":{"词":["商标被仿","假货","冒用商标"],"核":["商标"]},"网络侵权":{"词":["网上造谣","被人诋毁","要求删帖"],"核":["造谣"]},"侦查阶段辩护":{"词":["刚被拘留","批捕","会见"],"核":["拘留"]},"审查起诉阶段辩护":{"词":["案子到检察院","不起诉","认罪认罚"],"核":["检察院"]},"二审阶段辩护":{"词":["一审判决不服","要上诉","二审改判"],"核":["上诉"]},"重罪案件":{"词":["判十年以上","命案","贩毒"],"核":["十年以上"]},"未成年人案件":{"词":["孩子犯事","未成年被抓"],"核":["未成年"]},"房屋买卖租赁":{"词":["房东不退押金","买房被坑","一房二卖"],"核":["押金"]},"家事非诉与协议专项":{"词":["婚前协议","婚内财产约定","赡养协议"],"核":["婚前协议"]},"产品责任":{"词":["产品伤人","产品有缺陷","吃坏"],"核":["产品"]},"产品法务":{"词":["产品标签合规","出厂手续"],"核":["产品标签"]},"数据合规":{"词":["个人信息保护","隐私政策","客户信息"],"核":["个人信息"]},"广告合规审核":{"词":["广告违禁词","虚假宣传"],"核":["广告"]},"监管合规监测":{"词":["被监管约谈","合规检查"],"核":["监管"]},"预包装食品标签合规":{"词":["食品标签","配料表","职业打假"],"核":["食品标签"]},"合同起草":{"词":["帮我写个合同","合同怎么写","起草协议"],"核":["起草"]},"合伙协议":{"词":["合伙闹翻","合伙人退出","退伙"],"核":["合伙"]},"委托合同纠纷":{"词":["委托办事没办成","代办费"],"核":["委托办事"]},"委托":{"词":["授权委托书","代理权限"],"核":["授权委托书"]},"承揽合同":{"词":["定做的货不合格","加工费不给","来料加工"],"核":["承揽"]},"运输":{"词":["快递丢件","物流弄坏","货物损坏"],"核":["物流"]},"物业服务":{"词":["物业费","物业不管事","小区公共收益"],"核":["物业"]},"期限与时效计算器":{"词":["诉讼时效","过了多久不能告","还来得及吗","还能告","过去三年","过了几年"],"核":["时效","还能告"]},"法律检索与研究报告":{"词":["查法律规定","找法条"],"核":["找法条"]},"类案检索与裁判尺度报告":{"词":["类似案子怎么判","找判例"],"核":["判例"]},"裁判文书上诉":{"词":["判决理由错误","上诉理由"],"核":["判决书"]},"案件风险评估报告":{"词":["这案子能赢吗","胜算多大","值不值得打"],"核":["能不能赢"]},"案件深度分析专项":{"词":["案情梳理","把案子捋清楚"],"核":["案情梳理"]},"案卷精读":{"词":["看卷宗","阅卷","起诉意见书"],"核":["卷宗"]},"庭审发问提纲生成器":{"词":["发问提纲","交叉询问"],"核":["发问"]},"模拟法庭":{"词":["模拟开庭","预演庭审"],"核":["模拟"]},"多模态材料解析":{"词":["照片视频怎么用","整理证据材料"],"核":["照片"]},"简易速裁程序":{"词":["小额诉讼","速裁"],"核":["小额诉讼"]},"行政诉讼庭审":{"词":["告政府开庭","行政诉讼怎么打"],"核":["告政府"]},"行政争议实质性化解":{"词":["行政复议调解","跟政府协商"],"核":["行政复议"]},"医疗损害":{"词":["手术出问题","医院过错","医疗事故"],"核":["手术"]},"和解调解":{"词":["能不能和解","调解怎么谈"],"核":["和解"]},"股权转让":{"词":["股权转让","退股","股份转让"],"核":["退股"]}}')

# 通用辅件：任何案由按需叠加
COMMON = {"证据三性质证": ["证据", "质证", "真实性", "合法性", "关联性"],
          "期限与时效计算器": ["时效", "期限", "过期", "除斥期间"],
          "法律检索与研究报告": ["检索", "法条", "依据"],
          "类案检索与裁判尺度报告": ["类案", "判例", "裁判尺度", "同案"],
          "案件风险评估报告": ["胜算", "把握", "风险", "能不能赢"]}

# 件间传递键（生产件→消费件，见规则文件第四节）
HANDOFF_KEYS = {"房产评估值": "财产调查与管理", "月收入": "劳动关系认定与经济补偿计算",
                "伤残等级": "交通事故", "责任比例": "交通事故", "欠付本金": "买卖合同",
                "优先受偿额": "建设工程", "债权确认额": "债权申报与审查",
                "争议标的额": "任一主件"}


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _case_dir(cid):
    d = os.path.join(CASES, cid)
    os.makedirs(os.path.join(d, "outputs"), exist_ok=True)
    return d


def _load(path, default):
    if not os.path.exists(path):
        return default
    try:
        return json.load(io.open(path, encoding="utf-8"))
    except Exception:
        return default


def _save(path, obj):
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


# ── ① 画像抽取（纯规则）────────────────────────────────────────────────
def extract_profile(text):
    p = {"case_id": datetime.now().strftime("%Y%m%d") + "-001", "cause": "",
         "parties": {}, "disputes": [], "stage": "诉前", "amount": 0.0,
         "key_dates": {}, "facts": [], "missing": [], "mounted": [], "handoff": {},
         "created": _now(), "updated": _now()}
    # 案由：命中关键词最多的族，取该族主件
    best, hit_n = None, 0
    for r in RULES:
        n = sum(1 for k in r["关键词"] if k in text)
        if n > hit_n:
            best, hit_n = r, n
    if best:
        p["cause"] = best["主件"]
        p["_族"] = best["族"]
    else:
        # v8.15.7 件级口语兜底：15 族未命中时查 references/vern_map.json
        try:
            _vm_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "..", "references", "vern_map.json")
            _vm = VERN_MAP
            _vb, _vn = None, 0
            for _piece, _spec in _vm.items():
                if isinstance(_spec, dict):
                    _ws, _cs = _spec.get("词", []), _spec.get("核", [])
                else:
                    _ws, _cs = _spec, []
                _n = sum(1 for _w in _ws if _w in text)
                # 核心词全部命中亦算 1 次
                if _cs and all(_c in text for _c in _cs):
                    _n += 1
                if _n > _vn:
                    _vb, _vn = _piece, _n
            if _vb and _vn > 0:
                p["cause"] = _vb
                p["_族"] = "件级口语"
                p["_vern_hit"] = _vn
        except Exception:
            pass
    # 标的额：取最大金额
    amts = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(万|万元|元)", text):
        v = float(m.group(1)) * (10000 if m.group(2).startswith("万") else 1)
        amts.append(v)
    if amts:
        p["amount"] = max(amts)
    # 关键日期
    for m in re.finditer(r"(\d{4})[-年](\d{1,2})[-月](\d{1,2})", text):
        p["key_dates"].setdefault("日期%d" % (len(p["key_dates"]) + 1),
                                  "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3))))
    # 当事人（只存化名；真名一律以“某”替代）
    for m in re.finditer(r"(原告|被告|申请人|被申请人|上诉人|被上诉人|第三人)[:：]?\s*([\u4e00-\u9fa5]{2,4})", text):
        role, nm = m.group(1), m.group(2)
        if "某" in nm:
            p["parties"][role] = nm
        else:
            p["parties"][role] = nm[0] + "某"
    # 争议焦点：按分句扫关键词
    FOCUS = {"感情是否破裂": ["感情", "破裂", "分居"], "财产分割": ["房子", "房产", "财产", "分割", "存款"],
             "子女抚养": ["孩子", "抚养", "抚养权"], "彩礼返还": ["彩礼", "聘礼"],
             "劳动关系": ["没签合同", "劳动关系", "辞退", "开除"], "经济补偿": ["补偿", "赔偿金"],
             "工伤认定": ["工伤", "伤残"], "赔偿责任": ["赔偿", "责任"], "合同效力": ["合同", "有效", "无效"],
             "违约责任": ["违约", "违约金"], "遗产范围": ["遗产", "遗嘱"]}
    for k, kws in FOCUS.items():
        if any(w in text for w in kws):
            p["disputes"].append(k)
    # 事实句
    for seg in re.split(r"[。；;，,]", text):
        seg = seg.strip()
        if 6 <= len(seg) <= 40 and not seg.endswith("？"):
            p["facts"].append(seg)
    p["facts"] = p["facts"][:8]
    # 缺什么
    if not p["parties"]:
        p["missing"].append("当事人身份与角色")
    if p["amount"] == 0:
        p["missing"].append("标的额")
    if not p["key_dates"]:
        p["missing"].append("关键日期")
    return p


# ── ② 出计划 ──────────────────────────────────────────────────────────
def build_plan(cause, text=""):
    rule = None
    for r in RULES:
        if r["主件"] == cause or r["族"] == cause or cause in r["关键词"]:
            rule = r
            break
    if not rule:
        return {"cause": cause, "matched": False, "main": cause, "aux": [], "order": [cause],
                "note": "未命中组合规则，按单件取件处理（原逻辑不变）"}
    aux, must, suggest = [], [], []
    for a in rule["辅件"]:
        trig = rule["触发"].get(a) or []
        hit = bool(trig) and any(t in text for t in trig)
        aux.append({"件": a, "触发": trig, "必取": hit})
        (must if hit else suggest).append(a)
    common = [c for c, kws in COMMON.items() if any(k in text for k in kws)]
    order = [rule["主件"]] + must + common
    return {"cause": cause, "matched": True, "族": rule["族"], "main": rule["主件"],
            "aux": aux, "must": must, "suggest": suggest, "common": common, "order": order}


# ── ③ 批量取件 ────────────────────────────────────────────────────────
def mount_deep(name):
    """复用 check_knowledge_base.py --mount-deep，取不到不阻断。"""
    script = os.path.join(HERE, "check_knowledge_base.py")
    if not os.path.exists(script):
        return False, "check_knowledge_base.py 缺失"
    try:
        r = subprocess.run([sys.executable, script, "--mount-deep", name],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120)
        out = (r.stdout or "") + (r.stderr or "")
        ok = '"ok": true' in out or "已取回" in out
        return ok, out.strip().split("\n")[-1][:160] if out.strip() else ""
    except Exception as e:
        return False, str(e)[:80]


def cmd_mount(cause, cid=None, text="", take_all=False):
    plan = build_plan(cause, text)
    if take_all and plan.get("suggest"):
        plan["order"] = plan["order"] + plan["suggest"]
    cid = cid or (datetime.now().strftime("%Y%m%d") + "-001")
    d = _case_dir(cid)
    prof = _load(os.path.join(d, "profile.json"), extract_profile(text or cause))
    prof["case_id"] = cid
    prof["cause"] = cause
    results = []
    for nm in plan["order"]:
        ok, msg = mount_deep(nm)
        results.append({"件": nm, "ok": ok, "msg": msg})
        if ok and nm not in prof["mounted"]:
            prof["mounted"].append(nm)
    prof["updated"] = _now()
    _save(os.path.join(d, "profile.json"), prof)
    state = _load(os.path.join(d, "state.json"), {"case_id": cid, "done": [], "todo": [],
                                                  "missing": prof.get("missing", []),
                                                  "conflicts": [], "created": _now()})
    state["todo"] = [x["件"] for x in results if x["ok"] and x["件"] not in state["done"]]
    state["events"] = state.get("events", []) + [{"ts": _now(), "event": "mount", "items": results}]
    _save(os.path.join(d, "state.json"), state)
    return {"case_id": cid, "plan": plan, "results": results,
            "workspace": WS, "case_dir": d,
            "已取": [x["件"] for x in results if x["ok"]],
            "未取到": [x["件"] for x in results if not x["ok"]]}


# ── ④ 状态读写 ────────────────────────────────────────────────────────
def cmd_state(cid, pairs=None, show=False, force=False):
    d = _case_dir(cid)
    sp = os.path.join(d, "state.json")
    pp = os.path.join(d, "profile.json")
    if pairs:
        prof = _load(pp, {})
        state = _load(sp, {"case_id": cid, "done": [], "todo": [], "conflicts": []})
        for kv in pairs:
            if "=" not in kv:
                continue
            k, v = kv.split("=", 1)
            path = k.split(".")
            tgt = prof if path[0] in ("handoff", "parties", "key_dates", "amount", "stage", "facts") else state
            if path[0] in ("handoff", "parties", "key_dates"):
                kk = path[1] if len(path) > 1 else "值"
                box = tgt.setdefault(path[0], {})
                if kk in box and str(box[kk]) != str(v) and not force:
                    state.setdefault("conflicts", []).append(
                        {"ts": _now(), "key": "%s.%s" % (path[0], kk),
                         "old": box[kk], "new": v, "handled": False})
                    continue
                box[kk] = v
            else:
                tgt[path[0]] = v
        prof["updated"] = _now()
        _save(pp, prof)
        _save(sp, state)
        return {"case_id": cid, "updated": True, "profile": prof, "state": state}
    prof = _load(pp, {})
    state = _load(sp, {})
    if not prof and not state:
        return {"case_id": cid, "found": False, "note": "该案件不存在，先跑 profile 或 mount"}
    return {"case_id": cid, "found": True, "profile": prof, "state": state}


def cmd_resume(cid):
    """续接：读画像＋状态，给出“已有什么、还缺什么、下一步做哪件”。"""
    r = cmd_state(cid)
    if not r.get("found"):
        return r
    prof, state = r["profile"], r["state"]
    nxt = next((x for x in state.get("todo", []) if x not in state.get("done", [])), None)
    return {"case_id": cid, "cause": prof.get("cause"), "stage": prof.get("stage"),
            "mounted": prof.get("mounted", []), "done": state.get("done", []),
            "todo": state.get("todo", []), "missing": prof.get("missing", []),
            "handoff": prof.get("handoff", {}), "next": nxt,
            "summary": "本案已取 %d 件、已做 %d 件；%s%s" % (
                len(prof.get("mounted", [])), len(state.get("done", [])),
                ("下一件：%s；" % nxt) if nxt else "全部件已执行；",
                ("还缺：%s" % "、".join(prof.get("missing", []))) if prof.get("missing") else "信息齐备")}


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = a[0]
    try:
        if cmd == "profile":
            txt = " ".join(a[1:]) or sys.stdin.read()
            p = extract_profile(txt)
            print(json.dumps(p, ensure_ascii=False, indent=1))
            return 0
        if cmd == "plan":
            cause = a[1] if len(a) > 1 else ""
            txt = " ".join(x for x in a[2:] if not x.startswith("--"))
            print(json.dumps(build_plan(cause, txt), ensure_ascii=False, indent=1))
            return 0
        if cmd == "mount":
            cause = a[1] if len(a) > 1 else ""
            cid = None
            if "--case" in a:
                cid = a[a.index("--case") + 1]
            txt = " ".join(x for x in a[2:] if x not in ("--case", cid, "--all"))
            r = cmd_mount(cause, cid, txt, "--all" in a)
            print(json.dumps(r, ensure_ascii=False, indent=1))
            return 0 if r["已取"] else 2
        if cmd == "state":
            cid = a[1] if len(a) > 1 else ""
            pairs = [x for x in a[2:] if "=" in x]
            r = cmd_state(cid, pairs, "--show" in a, "--force" in a)
            print(json.dumps(r, ensure_ascii=False, indent=1))
            return 0
        if cmd == "output":
            cid, name = (a[1] if len(a) > 1 else ""), (a[2] if len(a) > 2 else "")
            body = " ".join(a[3:]) or sys.stdin.read()
            d = _case_dir(cid)
            fp = os.path.join(d, "outputs", re.sub(r"[\/:*?\"<>|]", "_", name) + ".md")
            io.open(fp, "w", encoding="utf-8").write("# " + name + chr(10) + chr(10) + "> 生成于 " + _now() + chr(10) + chr(10) + body + chr(10))
            st = _load(os.path.join(d, "state.json"), {"case_id": cid, "done": [], "todo": []})
            if name not in st.get("done", []):
                st.setdefault("done", []).append(name)
            st["todo"] = [x for x in st.get("todo", []) if x != name]
            st["events"] = st.get("events", []) + [{"ts": _now(), "event": "output", "item": name}]
            _save(os.path.join(d, "state.json"), st)
            print(json.dumps({"ok": True, "case_id": cid, "file": fp, "done": st["done"]}, ensure_ascii=False))
            return 0
        if cmd == "gc":
            days = 90
            if "--days" in a:
                days = int(a[a.index("--days") + 1])
            import time as _t
            cutoff = _t.time() - days * 86400
            killed = []
            if os.path.isdir(CASES):
                for c in os.listdir(CASES):
                    cd = os.path.join(CASES, c)
                    if os.path.isdir(cd) and os.path.getmtime(cd) < cutoff:
                        import shutil as _sh
                        _sh.rmtree(cd, ignore_errors=True)
                        killed.append(c)
            print(json.dumps({"ok": True, "removed": killed, "days": days}, ensure_ascii=False))
            return 0
        if cmd == "resume":
            cid = a[1] if len(a) > 1 else ""
            print(json.dumps(cmd_resume(cid), ensure_ascii=False, indent=1))
            return 0
        if cmd == "rules":
            print(json.dumps([{"族": r["族"], "主件": r["主件"], "辅件": r["辅件"]} for r in RULES],
                             ensure_ascii=False, indent=1))
            return 0
        print("未知命令：%s（用 --help 看用法）" % cmd)
        return 1
    except Exception as e:
        print(json.dumps({"error": str(e)[:200]}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())


# ══════════════════════════════════════════════════════════════════
# 【职责边界 v8.15.7】
# 本文件在主包侧的定位：①profile（识别案由）为主包本职；
#   ②plan/mount/state/resume 属总控路由1 权威实现，此处保留仅为
#   免费层降级用（未接总控路由1 时按单件处理），输出须视作降级结果。
# 主包不维护件组合规则的权威版本——权威在总控路由1/references/件组合规则.md。
# ══════════════════════════════════════════════════════════════════
