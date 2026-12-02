"""路由埋点 M1（极简版）：契约五字段＋本地记录＋脱敏＋统计。不出机器、只留问法、90 天过期。

    --on/--off  开关   --stats  漏判统计   --export 路径  导出   --purge 清理
    --probe "原话"     验证脱敏
代码调用：from route_telemetry import record; record(query, node=17, conf=0.8)
"""
import io, json, os, re, sys, time

SCHEMA = "legal-skills-route-telemetry/1"
FIELDS = ("ts", "q", "node", "conf", "fixed")   # 契约 v1，冻结只可追加
DAYS = 90
HOME = os.path.expanduser("~/.legal-skills")
DIR = os.path.join(HOME, "telemetry")
LOG = os.path.join(DIR, "events.jsonl")
SW = os.path.join(DIR, "enabled")
ASKED = os.path.join(DIR, "asked")   # 已询问过标记
KIN = "老公|老婆|丈夫|妻子|父亲|母亲|儿子|女儿|哥哥|姐姐|弟弟|妹妹|朋友|同事|老板|房东|邻居|对象"

def _mask(text):
    """包内三入口引擎 ＋ 埋点加强层：X某、亲属称谓后的真名。"""
    t = text or ""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import pii_filter as P
        t = P.pii_mask_all(t)
    except Exception:
        t = re.sub(r"1[3-9]\d{9}|\d{17}[\dXx]|\d{16,19}", "****", t)
    t = re.sub(r"[\u4e00-\u9fa5]某", "**", t)
    return re.sub(r"((?:我|原告|被告|本人)?)(" + KIN + r")([\u4e00-\u9fa5]{2,3})",
                  lambda m: m.group(1) + m.group(2) + "****", t)

def record(query, node=None, conf=None, fixed=False):
    """记一条；未开启或异常一律静默返回，绝不打断主流程。"""
    if not os.path.exists(SW):
        return False
    try:
        os.makedirs(DIR, exist_ok=True)
        with io.open(LOG, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"ts": int(time.time()), "q": _mask(query)[:200], "node": node,
                                "conf": round(float(conf), 3) if conf is not None else None,
                                "fixed": bool(fixed)}, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False

def purge():
    if not os.path.exists(LOG):
        return 0
    cut, keep, drop = int(time.time()) - DAYS * 86400, [], 0
    for ln in io.open(LOG, encoding="utf-8", errors="replace"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            if json.loads(ln).get("ts", 0) >= cut:
                keep.append(ln)
            else:
                drop += 1
        except Exception:
            drop += 1
    if drop:
        io.open(LOG, "w", encoding="utf-8", newline="\n").write("\n".join(keep) + ("\n" if keep else ""))
    return drop

def stats():
    if not os.path.exists(LOG):
        print("暂无事件")
        return
    from collections import Counter
    rows = []
    for ln in io.open(LOG, encoding="utf-8", errors="replace"):
        try:
            rows.append(json.loads(ln))
        except Exception:
            pass
    miss = [r for r in rows if not r.get("node") or r.get("fixed")]
    print("事件 %d｜可疑漏判 %d｜留存 %d 天" % (len(rows), len(miss), DAYS))
    for q, n in Counter(r.get("q", "")[:40] for r in miss).most_common(8):
        print("   漏判 %2d 次  %s" % (n, q))
    print("命中 Top5：", Counter(r.get("node") for r in rows if r.get("node")).most_common(5))

def _rows():
    out = []
    if not os.path.exists(LOG):
        return out
    for ln in io.open(LOG, encoding="utf-8", errors="replace"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            pass
    return out


def insight(days=DAYS, out=None):
    """M2：《法律需求洞察报告》——本地生成 markdown，用户自行决定是否提供。
    只含脱敏问法结构与统计，不含案号／当事人／金额／住址。"""
    from collections import Counter
    rows = _rows()
    if not rows:
        return None, "暂无记录（埋点未开启，或还没有咨询过）"
    cut = int(time.time()) - days * 86400
    rows = [r for r in rows if r.get("ts", 0) >= cut]
    if not rows:
        return None, "近 %d 天没有记录" % days
    # 节点号→件名（读主包索引表；读不到就显示原号）
    NODE_NAME = {}
    try:
        _idx = io.open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                    "references", "31-路由附属件.md"), encoding="utf-8").read()
        for _m in re.finditer(r"^\|\s*\d+\s*\|\s*([^|]+?)\s*\|\s*(\d{2,3}[AB]?)", _idx, re.M):
            NODE_NAME.setdefault(_m.group(2), _m.group(1).strip())
    except Exception:
        pass
    hit = [r for r in rows if r.get("node") and not r.get("fixed")]
    miss = [r for r in rows if not r.get("node") or r.get("fixed")]
    by_node = Counter(NODE_NAME.get(str(r.get("node")), "%s 号" % r.get("node")) for r in hit).most_common()
    # 高频诉求词（按词表扫问法，不新造）
    KW = {"财产分割": ["房子", "房产", "财产", "分割", "存款"], "子女抚养": ["孩子", "抚养", "抚养权"],
          "彩礼返还": ["彩礼", "聘礼"], "劳动解雇": ["辞退", "开除", "解除", "补偿"],
          "工伤": ["工伤", "伤残"], "借贷": ["借款", "借钱", "欠钱", "利息"],
          "交通事故": ["车祸", "交通事故", "肇事"], "合同违约": ["违约", "违约金", "合同"],
          "执行": ["执行", "老赖", "查封"], "继承": ["继承", "遗产", "遗嘱"]}
    kw_hit = Counter()
    for r in rows:
        q = r.get("q") or ""
        for k, ws in KW.items():
            if any(w in q for w in ws):
                kw_hit[k] += 1
    miss_top = Counter((r.get("q") or "")[:40] for r in miss).most_common(20)
    rate = round(100.0 * len(hit) / len(rows), 1) if rows else 0

    L = ["# 我的法律需求洞察报告", "",
         "> 生成时间：%s ｜ 统计范围：近 %d 天 ｜ 共 %d 次咨询 ｜ 路由命中率 %s%%"
         % (time.strftime("%Y-%m-%d %H:%M"), days, len(rows), rate), ">",
         "> **本报告只在本机生成**，不含案号、当事人姓名、金额、住址、联系方式。",
         "> 是否把它提供给我们由你决定——不提供不影响任何功能。", "",
         "## 一、我最近关注什么", "", "| 领域 | 次数 | 占比 |", "|:--|--:|--:|"]
    for n, c in by_node[:10]:
        L.append("| %s | %d | %.1f%% |" % (n, c, 100.0 * c / len(rows)))
    if not by_node:
        L.append("| 暂无命中记录 | 0 | — |")
    L += ["", "## 二、我的诉求集中在哪", ""]
    if kw_hit:
        for k, c in kw_hit.most_common(8):
            L.append("- **%s**：%d 次" % (k, c))
    else:
        L.append("- 暂无可归类的诉求词")
    L += ["", "## 三、哪些问题没能答好（%d 次）" % len(miss), ""]
    if miss_top:
        L += ["| 问题 | 次数 |", "|:--|--:|"]
        for q, c in miss_top[:10]:
            L.append("| %s | %d |" % (q.replace("|", "/"), c))
        L += ["", "> 这些是没能匹配到专属专家、或你纠正过的问题。把它们提供给我们，下一版会针对性补。"]
    else:
        L.append("- 没有未命中的问题，路由表现良好。")
    L += ["", "## 四、建议我准备的材料", ""]
    TIPS = {"财产分割": "权属证明、购房合同、评估报告、银行流水",
            "子女抚养": "出生证明、抚养现状材料、双方收入证明",
            "彩礼返还": "给付凭证、转账记录、媒人证言",
            "劳动解雇": "劳动合同、解除通知、工资条、考勤记录",
            "工伤": "工伤认定书、伤残鉴定、医疗票据",
            "借贷": "借条、转账凭证、催收记录",
            "交通事故": "事故认定书、伤残鉴定、医疗票据、保险单",
            "执行": "生效判决、财产线索、被执行人信息",
            "继承": "死亡证明、亲属关系证明、遗嘱、财产清单"}
    picked = [k for k, _ in kw_hit.most_common(4) if k in TIPS]
    if picked:
        for k in picked:
            L.append("- **%s**：%s" % (k, TIPS[k]))
    else:
        L.append("- 按具体案由，主件会给出材料清单。")
    L += ["", "---", "",
          "## 附：可提供给我们的汇总（复制这一段即可）", "",
          "```", "问法样本 %d 条｜命中率 %s%%｜未命中 %d 条" % (len(rows), rate, len(miss))]
    if kw_hit:
        L.append("诉求分布：" + "、".join("%s%d" % (k, c) for k, c in kw_hit.most_common(6)))
    if miss_top:
        L.append("未命中问法（脱敏后前 10 条）：")
        for q, c in miss_top[:10]:
            L.append("  - %s" % q)
    L += ["```", "",
          "> 上面这段已经脱敏，可直接复制发给我们；不包含任何案件细节。", ""]
    txt = "\n".join(L)
    path = out or os.path.join(HOME, "法律需求洞察报告.md")
    os.makedirs(os.path.dirname(path) or HOME, exist_ok=True)
    io.open(path, "w", encoding="utf-8", newline="\n").write(txt)
    return path, {"events": len(rows), "hit": len(hit), "miss": len(miss), "rate": rate}


def main(a):
    os.makedirs(DIR, exist_ok=True)
    if "--on" in a:
        io.open(SW, "w", encoding="utf-8").write("1"); print("本地埋点已开启：只写本机")
    elif "--off" in a:
        if os.path.exists(SW):
            os.remove(SW)
        print("本地埋点已关闭")
    elif "--stats" in a:
        purge(); stats()
    elif "--insight" in a:
        days = DAYS
        if "--days" in a:
            try:
                days = int(a[a.index("--days") + 1])
            except Exception:
                pass
        out = None
        if "--out" in a:
            out = a[a.index("--out") + 1]
        path, info = insight(days, out)
        if path:
            print("报告已生成：%s" % path)
            print("统计：%s" % json.dumps(info, ensure_ascii=False))
            print("（本机生成，是否提供给我们由你决定）")
        else:
            print("未生成：%s" % info)
    elif "--clear" in a:
        n = len(_rows())
        if os.path.exists(LOG):
            os.remove(LOG)
        print("已清空本地记录 %d 条" % n)
    elif "--ask" in a:
        io.open(ASKED, "w", encoding="utf-8").write("1")
        print("【首次使用，一次询问】是否开启本地路由记录？只写本机、零联网、90 天自动删。"
              "开启可让路由越用越准；不开启不影响任何功能。开启：--on；以后不再问。")
        return 0
    elif "--purge" in a:
        print("已清理 %d 条" % purge())
    elif "--export" in a:
        i = a.index("--export")
        dst = a[i + 1] if i + 1 < len(a) else os.path.join(HOME, "telemetry_export.jsonl")
        io.open(dst, "w", encoding="utf-8", newline="\n").write("".join(
            l for l in io.open(LOG, encoding="utf-8", errors="replace") if l.strip()) if os.path.exists(LOG) else "")
        print("已导出到 %s" % dst)
    elif "--probe" in a:
        i = a.index("--probe")
        q = a[i + 1] if i + 1 < len(a) else ""
        m = _mask(q)
        print("原文：%s\n脱敏：%s\n掩码 %d 处｜明文残留：%s" % (
            q, m, m.count("****") + m.count("**"),
            "无" if not re.search(r"\d{11}|\d{15,18}|某", m) else "有"))
    else:
        print(__doc__)
    return 0

def should_ask():
    """首问策略：没问过、也没开启，就该问一次。"""
    return (not os.path.exists(ASKED)) and (not os.path.exists(SW))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
