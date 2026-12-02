#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deepcheck.py — 深挖件增厚规矩检查（v8.15.7）

四条红线 + 通用层重复度检测。对着 101 件跑，违反即报。

用法：
    python scripts/deepcheck.py              # 检查本地深挖库全部件
    python scripts/deepcheck.py --piece 离婚纠纷
    python scripts/deepcheck.py --strict     # 有违规即 exit 2（供门禁调用）
"""
import io, os, re, sys, glob, zipfile

CN_DIGIT = "一二三四五六七八九十百千零两"

# v8.15.9（XF P1-5）：司法解释全称引用（法名前段常超 20 字，短法名正则漏计）
EXT = re.compile(r"(?:最高人民法院|最高人民检察院)关于[\u4e00-\u9fff、（）]{4,40}?"
                 r"(?:的解释|的规定|的批复|的答复)\s*第\s*[0-9０-９零一二三四五六七八九十百千]+\s*条")

REDLINES = [
    ("R1 模糊表述", r"视情况而定|需结合具体案情|根据具体情况确定|酌情处理(?!方案)|灵活把握",
     "出现含糊表述。要么给判断标准和依据，要么删掉这一段"),
    ("R2 无据数字", r"(?:通常|一般|多数|往往)[^。\n]{0,14}?(?:判|赔|支持|给)[^。\n]{0,10}?(\d{1,2})\s*%",
     "给了百分比却没写数据来源。必须附判例样本量或法条出处"),
    ("R3 缺最弱环节", None,
     "未指出本案由法律上最打不赢的一点。每件必须写“最弱环节”并说明应对"),
    ("R4 缺复盘纠错", None,
     "全程战例缺“判断有偏差的”自纠段。只写对的四舍五入是自吹"),
    ("R6 案号滥用", None,
     "案号超过 6 个，或有案号未带要旨说明（须写成 `“结论”—— 案号`）"),
    ("R5 待核清单空口说0条", None,
     "《待核清单》声明“0 条待核”却无已核明细——无法自证，第三方只能信或不信"),
]

# 通用能力特征词：命中说明件内在重复主包内容
COMMON_PATTERNS = {
    "104 号·证据三性": [r"三性审查", r"真实性[、，]\s*合法性[、，]\s*关联性", r"证据链完整"],
    "76 号·期限计算": [r"时效期间自", r"诉讼时效.{0,6}年", r"期限届满日"],
    "72 号·文书排版": [r"页边距", r"仿宋|黑体|楷体", r"行距"],

}

def deep_home():
    env = os.environ.get("LEGAL_DEEP_HOME", "").strip()
    cands = [os.path.expanduser(env)] if env else []
    cands += [os.path.join(os.path.expanduser("~"), "Desktop", "律师助手技能包"),
              os.path.join(os.path.expanduser("~"), "律师助手技能包")]
    for c in cands:
        if c and os.path.isdir(c):
            return c
    return None

def read_piece(zp):
    with zipfile.ZipFile(zp) as z:
        if "SKILL.md" not in z.namelist():
            return None
        return z.read("SKILL.md").decode("utf-8", "replace")

def check(name, txt, strict=False):
    body = txt.split("---", 2)[2] if txt.startswith("---") else txt
    n = len(re.sub(r"\s", "", body))
    issues = []
    # 将领级：旧形态看五模块，新形态看判断链，任一达标即可
    MODS = ("战例推演", "攻防", "裁判尺度", "作战图", "交付成品")
    got = sum(1 for m in MODS if m in body)
    CHAIN = ("判断链全景", "陷阱清单", "调用指令")
    chain_got = sum(1 for c in CHAIN if c in body) + (1 if body.count("### 节点") >= 3 else 0)
    if chain_got >= 3:
        tier = "将领级"
    elif got >= 4:
        tier = "将领级"
    elif n >= 20000:
        tier = "标准级"
    else:
        tier = "基础级"
    # R1
    for m in re.finditer(REDLINES[0][1], body):
        seg = body[max(0, m.start() - 90):m.end() + 60].replace(chr(10), " ")
        if re.search(r"法释|第[一二三四五六七八九十百0-9]+条|民法典|司法解释|规定第|不许写|不得写|禁止|切忌|不要写|视为未完成", seg):
            continue
        issues.append("R1 模糊表述：“%s”" % seg[:60])
    # R2
    for m in re.finditer(REDLINES[1][1], body):
        seg = body[max(0, m.start() - 90):m.end() + 60].replace(chr(10), " ")
        if re.search(r"例|样本|判例|案号|条|最高法|规定", seg):
            continue
        issues.append("R2 疑似无据百分比：“%s”" % seg[:70])
    # R3/R4 仅将领级要求
    if tier == "将领级" and chain_got < 3:
        if not re.search(r"最弱环节|最弱的一环|法律上最弱|打不赢", body):
            issues.append("R3 缺最弱环节")
        if "判断有偏差" not in body and "判断偏" not in body:
            issues.append("R4 缺复盘自纠")
    # R6 判例核验留痕（铁律09）
    _has_trace = False
    for _k in ('判例核验留痕', '判例核验说明', '检索式'):
        if _k in body:
            _has_trace = True
            break
    if not _has_trace:
        issues.append('R6 缺判例核验留痕（检索式/日期/源/档位，见铁律09）')
    else:
        _four = 0
        for _pat in ('检索式', '核验日期', '法宝', '元典', 'flk', '不设裁判尺度', '已核实', '可参考'):
            if _pat in body:
                _four += 1
        if _four < 2:
            issues.append('R6 留痕不完整（至少检索式+档位）')
    _NUM6 = re.findall(r'[（(]\d{4}[）)][^\s，。；、]{2,22}号', body)
    if len(_NUM6) > 6:
        issues.append('R6 案号 %d 个（超 6 上限）' % len(_NUM6))
    _bare = 0
    for _ln in body.splitlines():
        if re.search(r'[（(]\d{4}[）)][^\s，。；、]{2,22}号', _ln):
            if '真实判例' not in _ln and '可参考' not in _ln and '××' not in _ln:
                _bare += 1
    if _bare:
        issues.append('R6 有 %d 处案号未带要旨' % _bare)
    # R5：待核清单声明 0 条须附已核明细（将领级强制；其余档位只提示）
    _i5 = body.find(chr(10) + "## 待核清单")
    if _i5 < 0:
        _i5 = body.find("待核清单（装配前")
    if _i5 > 0:
        _end5 = body.find(chr(10) + "## ", _i5 + 5)
        _seg5 = body[_i5:(_end5 if _end5 > 0 else len(body))]
        _zero5 = re.search(r"共\s*\*{0,2}0\*{0,2}\s*条", _seg5)
        # 明细判定：必须有实际表格行（✅ 已核· 或 | 民法典 |），不接受声明句里的"核验通过"
        _detail5 = bool(re.search(r"✅\s*已核|已核条号明细|\|\s*民法典\s*\||\|\s*婚姻家庭编", _seg5))
        if _zero5 and not _detail5:
            if tier == "将领级":
                issues.append("R5 待核清单声明 0 条但无已核明细（无法自证）")
            else:
                issues.append("R5(建议) 待核清单可补已核明细以自证")
    # 通用层重复（仅将领级）
    dup = []
    if tier == "将领级":
        for slot, pats in COMMON_PATTERNS.items():
            hits = sum(1 for p in pats if re.search(p, body))
            if hits >= 2:
                dup.append(slot)
    # v8.15.9（XF P0-2／P1-5）：判断链件按“## 交付”三行接收（不要求交接卡）；统计带法名引用数
    advice = []
    if chain_got >= 3:
        _miss = [_k for _k in ("交付摘要", "建议下一件", "交接参数") if _k not in body]
        if _miss:
            advice.append("判断链件交付节缺 %s（不设交接卡，按交付节三行接收）" % "／".join(_miss))
    _cites = len(set(re.findall(r"《[^》]{2,60}》\s*第\s*(?:[0-9０-９]+|[零一二三四五六七八九十百千]+)\s*条", body))
                 | set(EXT.findall(body)))
    _fashi = len(set(re.findall(r"法释\s*〔\s*\d{4}\s*〕\s*\d+\s*号", body)))
    if chain_got < 3 and _cites + _fashi == 0:
        advice.append("未见带法名引用（全称法名／司法解释全称／法释号均未命中）")
    return {"件": name, "字数": n, "档": tier, "问题": issues, "建议": advice,
            "法条引用": _cites + _fashi, "判断链": chain_got >= 3, "疑似重复通用层": dup}

def main(argv):
    lib = deep_home()
    one = None
    if "--piece" in argv:
        one = argv[argv.index("--piece") + 1]
    strict = "--strict" in argv
    if not lib:
        print("深挖库未挂载（设 LEGAL_DEEP_HOME 或放到桌面/律师助手技能包）。跳过检查。")
        return 0
    targets = sorted(glob.glob(os.path.join(lib, "*.zip")))
    if one:
        targets = [p for p in targets if os.path.basename(p)[:-4] == one]
    rows = []
    for zp in targets:
        txt = read_piece(zp)
        if not txt:
            continue
        rows.append(check(os.path.basename(zp)[:-4], txt, strict))
    bad = [r for r in rows if r["问题"]]
    tier_cnt = {}
    for r in rows:
        tier_cnt[r["档"]] = tier_cnt.get(r["档"], 0) + 1
    print("检查 %d 件 ｜ 档位 %s" % (len(rows), tier_cnt))
    print("违规 %d 件" % len(bad))
    _nch = sum(1 for r in rows if r.get("判断链"))
    print("形态：判断链 %d 件／表卡 %d 件 ｜ 带法名引用（去重）合计 %d 处（判断链件按设计不存法条原文）"
          % (_nch, len(rows) - _nch, sum(r.get("法条引用", 0) for r in rows)))
    _adv = [r for r in rows if r.get("建议")]
    if _adv:
        print("建议 %d 件（不阻断，judgment-chain 件按交付节三行接收）" % len(_adv))
        for r in _adv[:8]:
            print("  [%s] %s" % (r["件"], "；".join(r["建议"][:2])))
    for r in bad:
        print("\n  [%s] %s（%d 字）" % (r["档"], r["件"], r["字数"]))
        for i in r["问题"][:6]:
            print("     - %s" % i)
        if r["疑似重复通用层"]:
            print("     - 疑似重复通用层：%s（应上移主包）" % "、".join(r["疑似重复通用层"]))
    if strict and bad:
        return 2
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
