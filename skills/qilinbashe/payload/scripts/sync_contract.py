#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""契约单一事实源（v8.15.10）：口径见 references/31-路由附属件.md §深挖件对接索引。
表=判据表（表卡形态数 ### 表；判断链形态数业务表格块，扣定档表与包装表）；卡=### 卡；
节点=### 节点（仅判断链，不得以节点数冒充卡数）；演算=### 演算。
用法：--check 只校不改（doctor REG-163 调用）。
"""
import os
import re
import sys
import glob
import zipfile

LIB = "律师助手技能包"


def _dirs(root):
    out = []
    for c in [os.path.expanduser(os.environ.get("LEGAL_DEEP_HOME", "").strip() or "~"),
              os.path.dirname(os.path.abspath(root))]:
        c = c if c.endswith(LIB) else os.path.join(c, "Desktop", LIB) if c.startswith(os.path.expanduser("~")) else os.path.join(c, LIB)
        if os.path.isdir(c) and glob.glob(os.path.join(c, "*.zip")) and c not in out:
            out.append(c)
    return out


def _scale(text):
    fm = re.match(r"^---\s*\r?\n(.*?)\r?\n---", text, re.S)
    body = text[fm.end():] if fm else text
    chain = ("判断链全景" in body) and ("陷阱清单" in body)
    tbl = len(re.findall(r"(?m)^#{3}\s*表\s*\d", body))
    if chain:
        lines = body.splitlines()
        blks, cur = [], None
        for i, ln in enumerate(lines):
            if re.match(r"^\s*\|.*\|\s*$", ln):
                cur = [i, i] if cur is None else [cur[0], i]
            elif cur:
                blks.append(tuple(cur)); cur = None
        if cur:
            blks.append(tuple(cur))
        heads = [(i, len(m.group(1))) for i, ln in enumerate(lines) for m in [re.match(r"^(#{2,4})\s", ln)] if m]
        drop = []
        for k, (i, lv) in enumerate(heads):
            end = len(lines)
            for j, lv2 in heads[k + 1:]:
                if lv2 <= lv:
                    end = j; break
            if any(w in lines[i] for w in ("复杂度定档", "档位映射", "待核清单")):
                drop.append((i, end))
        tbl = len([x for x in blks if not any(a < x[0] < b for a, b in drop)])
    return dict(chain=chain, tbl=tbl,
                card=None if chain else len(re.findall(r"(?m)^#{3}\s*卡\s*\d", body)),
                node=len(re.findall(r"(?m)^#{3}\s*节点\s*\d", body)) if chain else None,
                calc=len(re.findall(r"(?m)^#{3}\s*演算", body)))


def check(root):
    """返回 (ok, detail)；库未挂载时 ok=None（调用方按 SKIP 处理）。"""
    dirs = _dirs(root)
    if not dirs:
        return None, "深挖库未挂载（LEGAL_DEEP_HOME 或 ~/Desktop/%s），按环境缺件跳过" % LIB
    deep = {}
    for zp in sorted(glob.glob(os.path.join(dirs[0], "*.zip"))):
        try:
            with zipfile.ZipFile(zp) as z:
                c = [n for n in z.namelist() if n.endswith("SKILL.md")]
                if c:
                    deep[os.path.splitext(os.path.basename(zp))[0]] = _scale(z.read(c[0]).decode("utf-8", "replace"))
        except Exception:
            continue
    if len(deep) < 2:
        return None, "深挖库未挂载或件数不足（实测 %d 件），按环境缺件跳过" % len(deep)
    main = {}
    for md in glob.glob(os.path.join(root, "agents", "*.md")):
        for ln in open(md, encoding="utf-8"):
            m = re.search(r"本件[→即]《([^》]+)》", ln)
            s = re.search(r"成品件\*\*表 (\d+)／(?:卡|节点) (\d+)／演算 (\d+)\*\*", ln)
            if m and s:
                main[m.group(1)] = (int(s.group(1)), int(s.group(2)), int(s.group(3)))
    t = dict(tbl=0, card=0, node=0, calc=0)
    for sc in deep.values():
        for k in t:
            if sc.get(k) is not None:
                t[k] += sc[k]
    bad = []
    for name, sc in deep.items():
        want = (sc["tbl"], sc["node"] if sc["chain"] else sc["card"], sc["calc"])
        got = main.get(name)
        if not got:
            bad.append("%s：主包无对接句" % name)
        elif got != want:
            bad.append("%s：对接句%s≠件侧%s" % (name, got, want))
    bad += ["%s：件侧无此件" % n for n in main if n not in deep]
    idx = open(os.path.join(root, "references", "31-路由附属件.md"), encoding="utf-8").read()
    m = re.search(r"表 (\d+) 张＋卡 (\d+) 件＋节点 (\d+) 条＋演算 (\d+) 段", idx)
    if not m:
        bad.append("索引合计行未按四元组申报")
    elif tuple(int(x) for x in m.groups()) != (t["tbl"], t["card"], t["node"], t["calc"]):
        bad.append("索引合计%s≠件侧%s" % (m.groups(), tuple(t.values())))
    s = [sum(g[i] for g in main.values()) for i in range(3)]
    if s != [t["tbl"], t["card"] + t["node"], t["calc"]]:
        bad.append("对接句之和%s≠索引基线%s" % (s, [t["tbl"], t["card"] + t["node"], t["calc"]]))
    detail = ("深挖件 %d 件（判断链 %d／表卡 %d）；件侧合计 表%d／卡%d／节点%d／演算%d"
              % (len(deep), sum(1 for x in deep.values() if x["chain"]),
                 sum(1 for x in deep.values() if not x["chain"]),
                 t["tbl"], t["card"], t["node"], t["calc"]))
    if bad:
        return False, detail + "；不符 %d 处：%s" % (len(bad), "；".join(bad[:3]))
    return True, detail + "；对接句 %d 条逐件相符、索引合计四元组复算一致" % len(deep)


if __name__ == "__main__":
    _ok, _d = check(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    print(("[%s] " % ("SKIP" if _ok is None else ("PASS" if _ok else "FAIL"))) + _d)
    sys.exit(0 if _ok is not False else 1)
