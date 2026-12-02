# check_knowledge_base.py: 运行时依赖脚本（技能运行调用）
# -*- coding: utf-8 -*-
"""
check_knowledge_base.py —— 可选增强资料（法律法规知识库）注入状态查询

v6.1.0 输出改版（评测·运行稳定性优化）：
  - 知识库是"可选增强"，未注入是正常降级状态，不是错误——输出不再使用 ❌ 报错样式，
    不再罗列本机绝对路径（避免暴露个人信息、避免"看起来像故障"）；
  - 除 --kb-dir 指向的目录无效外，一律退出码 0（信息型输出）；
  - 新增 --self-test：离线自校验（不读用户环境），供包内自检做命令链冒烟。

用法：
    python scripts/check_knowledge_base.py [--kb-dir 知识库根目录]
    python scripts/check_knowledge_base.py --self-test
    python scripts/check_knowledge_base.py --kb-ids            # 三库 kb_id 映射（含环境变量覆盖结果）
    python scripts/check_knowledge_base.py --verify-online     # 按在线快照核验 kb_id 是否有效（无快照即 SKIP，不假绿）
    python scripts/check_knowledge_base.py --deep-list         # 列出本地深挖库可取的件（zip 真版＋ima 平铺）
    python scripts/check_knowledge_base.py --mount-deep "件名" [--edition 个人事务版] [--out 目录]

自动探测（按顺序，静默）：<技能包>/知识库、<技能包>/../知识库、
~/.hermes/knowledge/legal（--kb-dir 显式指定优先）。

本版（v8.16.13）联动修正：
  ① 个人事务版／校园与家庭版 kb_id 更新为线上有效库（旧库已被删除，取件会静默取空）；
     支持 LEGAL_IMA_KB_IDS 环境变量（JSON）覆盖，库重建后无需改包；
  ② LEGAL_DEEP_FLAT 支持三种指向：技能包根目录／单个 *-ima版 目录／技能包 zip；
     未设时自动探测桌面同名目录与同名 zip（只留 zip 也能取件）；
  ③ --mount-deep 新增 --edition（企业／个人／校园）选档，回执带 edition_scope；
  ④ LEGAL_DEEP_PACK 显式设为 off 时硬关闭本地取件（文档与实现同频）。
"""
import os
import re
import sys
import time
import json

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except (AttributeError, ValueError):
    pass

# 5 部可选增强资料（核心功能不依赖它们，包内离线法条库已兜底）
KB_ITEMS = [
    {"name": "离线法条全集", "file": "离线法条精华.md", "min_size": 50_000,
     "impact": "进一步扩充离线兜底法条的覆盖广度（包内第十三章核心法条兜底不受影响）"},
    {"name": "省域司法指引全集", "file": "省域司法指引.md", "min_size": 30_000,
     "impact": "区域化裁判口径参考（未注入时按全国口径输出并标注）"},
    {"name": "案例库全集", "file": "案例库.md", "min_size": 30_000,
     "impact": "更多实操案例参考（未注入时用包内 30+ 节示例库）"},
    {"name": "使用手册全集", "file": "使用手册.md", "min_size": 20_000,
     "impact": "图文版上手教程（未注入时看 README 与 FAQ 即可）"},
    {"name": "相关法规汇编", "file": "相关法规汇编.md", "min_size": 50_000,
     "impact": "跨领域法规检索广度（未注入时核心法条经包内速查索引兜底）"},
]


def probe_kb_dirs(src_dir):
    """探测候选知识库目录（返回绝对路径列表；仅内部使用，不对外打印完整路径）。"""
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(src_dir, "知识库"),
        os.path.join(src_dir, "..", "知识库"),
        os.path.join(home, ".hermes", "knowledge", "legal"),
    ]
    return [os.path.abspath(p) for p in candidates]


def self_test():
    """离线自校验：不访问用户环境，验证判定逻辑与输出格式。"""
    assert len(KB_ITEMS) == 5, "应为 5 部可选资料"
    assert all(k["file"].endswith(".md") and k["min_size"] > 0 for k in KB_ITEMS)
    sample = render_status_block(found_dir=None, results=[(True, 60_000), (False, 0), (True, 5_000), (False, 0), (True, 10_000)])
    text = "\n".join(sample)
    for kw in ("不影响", "核心功能", "不是包损坏"):
        assert kw in text, "输出缺少要素: " + kw
    assert "❌" not in text, "输出不应出现报错样式"
    # v8.16.13：三库映射与选档解析的离线自检（不读用户环境）
    assert set(IMA_LIBS) == {"企业法务与律师版", "个人事务版", "校园与家庭版"}, "三库映射键应固定"
    assert all(v.startswith("ima_kb_") for v in IMA_LIBS.values()), "kb_id 形态异常"
    assert _edition_arg("个人") == "个人事务版", "选档别名解析失败"
    assert _edition_arg("企业法务与律师版-ima版") == "企业法务与律师版", "选档目录名解析失败"
    print("知识库校验脚本自校验通过（5 部资料定义 + 人话输出模板 + 三库映射 + 选档解析）。")
    return 0


def render_status_block(found_dir, results):
    """把注入结果渲染成人话状态卡。results: [(present_and_enough, size), ...]"""
    lines = []
    ok = sum(1 for p, _ in results if p)
    if found_dir is None:
        lines.append("★ 几份补充参考资料还没放进来，这是正常的，不是包损坏。案情分析、文书初稿、赔偿计算、法条核对都不受影响，可以直接用。")
        lines.append("【补充参考资料·状态】5 份扩充资料（离线法条全集、省域司法指引、案例库全集、使用手册、相关法规汇编）还没放进来。")
        lines.append("这不影响任何核心功能——案情分析、文书初稿、赔偿计算、法条核对（内置核心法条库）、期限提醒均可直接使用。")
        lines.append("想导入时说一声\u201c知识库导入\u201d，或放置资料后重跑本命令确认；也可以一直不导入，安心用核心功能。")
        return lines
    lines.append("【可选增强资料·注入状态】已导入 %d/5 部（目录已找到，内容完整度如下）：" % ok)
    for item, (present, size) in zip(KB_ITEMS, results):
        if present:
            lines.append("  · %s：可用（%d KB）" % (item["name"], size // 1024))
        elif size > 0:
            lines.append("  · %s：文件偏小，可能不完整——对应参考能力暂用内置备用方式（%s）" % (item["name"], item["impact"]))
        else:
            lines.append("  · %s：未导入——该能力用内置备用方式（%s）" % (item["name"], item["impact"]))
    if ok == len(KB_ITEMS):
        lines.append("全部就绪，增强能力全量可用。")
    else:
        lines.append("未导入的部分不影响核心功能，需要时再补即可。")
    return lines


# ===== v8.14.1：本地深挖库取件（按案由命中后取件到工作区）=====
DEEP_LIB_NAME = "律师助手技能包"      # 本地深挖库约定目录名（可用环境变量 LEGAL_DEEP_HOME 覆盖）
WORK_DIR_NAME = ".deep_workspace"
WORK_DIR_DEFAULT = os.path.join(os.path.expanduser("~"), ".legal-skills")

# v8.15.12（YD 联动口）：ima 三库 KB 标识入包，31 号与在线取件直接可映射，不再靠模型猜库
# v8.16.13（WB P0-1）：个人事务版／校园与家庭版两库已重建换 ID，旧 ID 指向已删除空库，
# 按旧 ID 取件会静默取空——此处改为线上有效 ID；库再次重建时用 LEGAL_IMA_KB_IDS 覆盖即可，不必改包。
IMA_LIBS_DEFAULT = {"企业法务与律师版": "ima_kb_oxaeIJsZ",
                    "个人事务版": "ima_kb_YqkJGNp9",
                    "校园与家庭版": "ima_kb_dbdX34K7"}
IMA_EXPECT_DEFAULT = {"企业法务与律师版": 116, "个人事务版": 55, "校园与家庭版": 39}
IMA_EDITION_ALIASES = {
    "企业": "企业法务与律师版", "企业版": "企业法务与律师版", "企业法务与律师版": "企业法务与律师版",
    "个人": "个人事务版", "个人版": "个人事务版", "个人事务版": "个人事务版",
    "校园": "校园与家庭版", "校园版": "校园与家庭版", "校园与家庭版": "校园与家庭版",
    "family": "校园与家庭版", "personal": "个人事务版", "enterprise": "企业法务与律师版",
}


def _load_ima_env():
    """读 LEGAL_IMA_KB_IDS（JSON）覆盖库映射与期望件数；解析失败保留默认，不抛错。

    支持两种形状：
      {"个人事务版": "ima_kb_xxx"}
      {"个人事务版": {"kb_id": "ima_kb_xxx", "expect_md": 55}}
    """
    libs = dict(IMA_LIBS_DEFAULT)
    expect = dict(IMA_EXPECT_DEFAULT)
    raw = (os.environ.get("LEGAL_IMA_KB_IDS") or "").strip()
    if raw:
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if k not in libs:
                        continue
                    if isinstance(v, dict):
                        if v.get("kb_id"):
                            libs[k] = str(v["kb_id"]).strip()
                        if v.get("expect_md"):
                            expect[k] = int(v["expect_md"])
                    elif isinstance(v, str) and v.strip():
                        libs[k] = v.strip()
        except (ValueError, TypeError):
            pass
    return libs, expect


IMA_LIBS, IMA_EXPECT = _load_ima_env()


def _edition_arg(raw):
    """把 --edition 的宽松写法归一为三个库名；认不出返回 None。"""
    s = (raw or "").strip()
    if not s:
        return None
    b = os.path.basename(os.path.normpath(s))
    for suf in ("-ima版", "_ima版"):
        if b.endswith(suf):
            b = b[:-len(suf)]
    for key in (b, s):
        if key in IMA_EDITION_ALIASES:
            return IMA_EDITION_ALIASES[key]
    return None


def _edition_of(path):
    """flat 目录名 → 版本名（企业法务与律师版-ima版 → 企业法务与律师版）。"""
    b = os.path.basename(os.path.normpath(path))
    for suf in ("-ima版", "_ima版"):
        if b.endswith(suf):
            return b[:-len(suf)]
    return b


def _pack_state():
    """LEGAL_DEEP_PACK 三态：off（显式关闭）／on（显式开启）／unset（未配置，本地仍可用）。"""
    v = (os.environ.get("LEGAL_DEEP_PACK") or "").strip().lower()
    if v in ("off", "0", "false", "no", "关闭"):
        return "off"
    if v in ("on", "1", "true", "yes", "auto", "开"):
        return "on"
    return "unset"


def _kb_id_file():
    """相邻 ima 技能包里的 ima库配置.json（若在），用于回显“包内写死值 vs 本地配置”是否同源。"""
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for root in _flat_roots(src):
        p = os.path.join(root, "ima库配置.json") if os.path.isdir(root) else None
        if p and os.path.exists(p):
            return p
    return None


def kb_ids():
    """一行 JSON 输出三库映射，31 号与在线取件直接取用。"""
    payload = {"ok": True,
               "libraries": [{"edition": k, "kb_id": v, "expect_md": IMA_EXPECT.get(k)}
                             for k, v in IMA_LIBS.items()],
               "source": "env:LEGAL_IMA_KB_IDS" if (os.environ.get("LEGAL_IMA_KB_IDS") or "").strip() else "package",
               "pack_state": _pack_state(),
               "note": "ima 在线多库并挂时按客群作选库优先序、不作拒答理由；本地 flat 按 --edition 选档，未指定按企业→个人→校园"}
    cfg = _kb_id_file()
    if cfg:
        try:
            data = json.load(open(cfg, encoding="utf-8"))
            local = data.get("libraries") or {}
            diff = {k: {"package": IMA_LIBS.get(k), "local": v} for k, v in local.items()
                    if k in IMA_LIBS and v != IMA_LIBS.get(k)}
            payload["local_config"] = {"found": True, "same": not diff}
            if diff:
                payload["local_config"]["diff"] = diff
                payload["next"] = "本地 ima 配置与主包 kb_id 不一致：以线上控制台为准，用 LEGAL_IMA_KB_IDS 覆盖或同步配置"
        except (OSError, ValueError):
            payload["local_config"] = {"found": True, "readable": False}
    else:
        payload["local_config"] = {"found": False}
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def verify_online(path=None):
    """按“ima 控制台导出的只读快照”核验 kb_id 是否有效（无凭据时不联网、不臆断）。

    快照格式（最小）：
      {"libraries": {"个人事务版": {"kb_id": "ima_kb_xxx", "has_deleted": false,
                                    "knowledge_total_size": 55}}}
    退出码：0 全部有效／2 有失效或件数不符／3 未提供快照（按 SKIP 处理，不计入通过）
    """
    p = (path or os.environ.get("LEGAL_IMA_SNAPSHOT") or "").strip() \
        or os.path.join(os.path.expanduser("~"), "Desktop", "ima库快照.json")
    p = os.path.expanduser(p)
    if not os.path.exists(p):
        print(json.dumps({"ok": False, "reason": "snapshot_not_configured",
                          "path_hint": "~/Desktop/ima库快照.json 或 LEGAL_IMA_SNAPSHOT",
                          "note": "未提供在线快照＝未验证，不得按通过计；有凭据时从 ima 控制台导出库列表快照后重跑"},
                         ensure_ascii=False))
        return 3
    try:
        data = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "reason": "snapshot_unreadable", "detail": str(exc)[:120]},
                         ensure_ascii=False))
        return 3
    libs = data.get("libraries") or {}
    bad, rows = [], []
    for ed, kb in IMA_LIBS.items():
        item = libs.get(ed)
        if not isinstance(item, dict):
            bad.append("%s 快照缺库" % ed)
            rows.append({"edition": ed, "package_kb_id": kb, "status": "missing"})
            continue
        deleted = bool(item.get("has_deleted"))
        size = item.get("knowledge_total_size")
        row = {"edition": ed, "package_kb_id": kb, "online_kb_id": item.get("kb_id"),
               "has_deleted": deleted, "knowledge_total_size": size,
               "expect_md": IMA_EXPECT.get(ed)}
        if item.get("kb_id") != kb:
            bad.append("%s kb_id 不一致（包内 %s／线上 %s）" % (ed, kb, item.get("kb_id")))
            row["status"] = "kb_id_mismatch"
        elif deleted:
            bad.append("%s 线上库已删除（has_deleted=true）" % ed)
            row["status"] = "deleted"
        elif size is not None and IMA_EXPECT.get(ed) is not None and int(size) != int(IMA_EXPECT[ed]):
            bad.append("%s 文档数 %s ≠ 期望 %s" % (ed, size, IMA_EXPECT[ed]))
            row["status"] = "count_mismatch"
        else:
            row["status"] = "ok"
        rows.append(row)
    out = {"ok": not bad, "checked_at_source": data.get("exported_at"), "libraries": rows}
    if bad:
        out["problems"] = bad
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not bad else 2


def probe_deep_dirs(src):
    """候选深挖库目录：环境变量优先，其次约定目录（不写死绝对路径）。"""
    cands = []
    env = os.environ.get("LEGAL_DEEP_HOME", "").strip()
    if env:
        cands.append(os.path.expanduser(env))
    cands.append(os.path.join(os.path.expanduser("~"), "Desktop", DEEP_LIB_NAME))
    cands.append(os.path.join(os.path.dirname(src), DEEP_LIB_NAME))
    cands.append(os.path.join(os.path.expanduser("~"), DEEP_LIB_NAME))
    out = []
    for c in cands:
        if c and os.path.isdir(c) and c not in out:
            out.append(c)
    return out


FLAT_LIB_NAME = "技能包-ima版"
FLAT_EDITIONS = ("企业法务与律师版-ima版", "个人事务版-ima版", "校园与家庭版-ima版")


def _zip_entry_name(info):
    """zip 条目名解码：UTF-8 标志位优先，否则按 cp437→gbk 还原（Windows 打包常见）。"""
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    try:
        return name.encode("cp437").decode("gbk")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return name


def _flat_roots(src):
    """ima 包的候选根：目录或 zip。LEGAL_DEEP_FLAT 可指向根目录／单库目录／zip。"""
    cands = []
    env = os.environ.get("LEGAL_DEEP_FLAT", "").strip()
    if env:
        p = os.path.expanduser(env)
        if os.path.isfile(p) and p.lower().endswith(".zip"):
            cands.append(p)
        elif os.path.isdir(p):
            base = os.path.basename(os.path.normpath(p))
            if _edition_of(base) in IMA_LIBS_DEFAULT:
                cands.append(os.path.dirname(os.path.normpath(p)))
            else:
                cands.append(os.path.normpath(p))
    home = os.path.expanduser("~")
    for base in (os.path.join(home, "Desktop"), os.path.dirname(src), home):
        cands.append(os.path.join(base, FLAT_LIB_NAME))
        cands.append(os.path.join(base, FLAT_LIB_NAME + ".zip"))
    out = []
    for c in cands:
        if not c:
            continue
        if os.path.isdir(c) or (os.path.isfile(c) and c.lower().endswith(".zip")):
            if c not in out:
                out.append(c)
    return out


def flat_sources(src):
    """展开为 [(kind, root, prefix, edition)]；kind=dir/zip，prefix 为目录前缀（dir 时为绝对路径）。"""
    out = []
    for root in _flat_roots(src):
        if os.path.isdir(root):
            if _edition_of(os.path.basename(os.path.normpath(root))) in IMA_LIBS_DEFAULT:
                out.append(("dir", root, root, _edition_of(os.path.basename(os.path.normpath(root)))))
                continue
            for ed in FLAT_EDITIONS:
                d = os.path.join(root, ed)
                if os.path.isdir(d):
                    out.append(("dir", root, d, _edition_of(ed)))
        else:
            try:
                import zipfile
                with zipfile.ZipFile(root) as zf:
                    names = [_zip_entry_name(i) for i in zf.infolist()]
            except (OSError, zipfile.BadZipFile):
                continue
            # v8.16.16：按官方装配说明压出的 zip 常带一层同名根目录
            # （技能包-ima版/企业法务与律师版-ima版/…）。旧逻辑只认“ed/”前缀，
            # 带根目录时整体判为未装配、回执 probed 为空且静默降 QB-T14。此处加前缀归一。
            tops = {n.split("/")[0] for n in names if "/" in n}
            wrap = (next(iter(tops)) + "/") if len(tops) == 1 else ""
            for ed in FLAT_EDITIONS:
                for prefix in (ed + "/", (wrap + ed + "/") if wrap else None):
                    if prefix and any(n.startswith(prefix) for n in names):
                        out.append(("zip", root, prefix, _edition_of(ed)))
                        break
    return out


def _flat_files(src):
    """[(kind, root, prefix, edition, [件名...])]，只列深挖件，不含外壳／目录／说明／规范。"""
    out = []
    for kind, root, prefix, ed in flat_sources(src):
        names = []
        if kind == "dir":
            try:
                files = sorted(os.listdir(prefix))
            except OSError:
                files = []
        else:
            import zipfile
            try:
                with zipfile.ZipFile(root) as zf:
                    files = sorted({_zip_entry_name(i).split("/")[-1] for i in zf.infolist()
                                    if _zip_entry_name(i).startswith(prefix) and not _zip_entry_name(i).endswith("/")})
            except (OSError, zipfile.BadZipFile):
                files = []
        for f in files:
            if not f.lower().endswith(".md"):
                continue
            if f.startswith(("外壳-", "总控路由1-")):
                continue
            if any(k in f for k in ("目录", "说明", "规范")):
                continue
            nm = f[:-3]
            if nm not in names:
                names.append(nm)
        out.append((kind, root, prefix, ed, names))
    return out


def probe_flat_dirs(src):
    """兼容旧接口：返回可用单文件库目录（仅 dir 形态）。zip 形态走 flat_sources。"""
    return [prefix for kind, _root, prefix, _ed in flat_sources(src) if kind == "dir"]


def _flat_meta(txt):
    """从 ima 版件首两行回读对接四字段；缺字段返回空，不臆造。
    样例：
      # 交通事故（对应主包 05 号 交通事故责任纠纷（第二阶、第三阶、第五阶））
      > 版本 v1.7.2 ｜ 适配主包 v8.15.7 ｜ 契约 表 14 张＋卡 15 件＋演算 7 段 ｜ 企业法务与律师版
    """
    meta = {"main_node": None, "version": None, "adapts_main": None,
            "deliverables_scale": None, "law_baseline_date": None}
    lines = [x.strip() for x in (txt or "").split(chr(10))[:6] if x.strip()]
    if lines and lines[0].startswith("#") and "对应主包" in lines[0]:
        # v8.16.16：首行形如“# 件名（对应主包 05 号 案由（第二阶、第三阶））”，
        # 取“对应主包”之后、只剥一次最外层闭合括号；旧正则把内层“）”吃进 main_node。
        seg = lines[0].split("对应主包", 1)[1].strip()
        if seg.endswith("）") or seg.endswith(")"):
            seg = seg[:-1].rstrip()
        meta["main_node"] = seg or None
    for ln in lines[1:4]:
        if "｜" not in ln:
            continue
        for seg in ln.lstrip("> ").split("｜"):
            seg = seg.strip()
            if seg.startswith("版本"):
                meta["version"] = seg.replace("版本", "").strip()
            elif seg.startswith("适配主包"):
                meta["adapts_main"] = seg.replace("适配主包", "").strip()
            elif seg.startswith("契约"):
                meta["deliverables_scale"] = seg.replace("契约", "").strip()
            elif "基准日" in seg:
                meta["law_baseline_date"] = seg.split("基准日")[-1].strip(" ：:")
    # v8.15.10：件首无基准日时回读文末 yaml 块（156 件有），原回执该字段恒为 null
    if not meta["law_baseline_date"]:
        m = re.search(r"(?m)^law_baseline_date:\s*(\S+)", txt or "")
        if m:
            meta["law_baseline_date"] = m.group(1)
    return meta


def _edition_scope(txt):
    m = re.search(r"(?m)^edition_scope:\s*(.+?)\s*$", txt or "")
    return m.group(1).strip() if m else None


def flat_list():
    """单文件库件名列表（去重，跨三库取并集）。"""
    seen = []
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for _kind, _root, _prefix, _ed, names in _flat_files(src):
        for nm in names:
            if nm not in seen:
                seen.append(nm)
    return seen


def deep_list():
    """列出本地深挖库可取的件（只读，不回显绝对路径）。"""
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _pack_state() == "off":
        print(json.dumps({"ok": False, "reason": "deep_pack_off",
                          "note": "LEGAL_DEEP_PACK=off：按文档口径不探测、不取件；改为 on 或 unset 即恢复"},
                         ensure_ascii=False))
        return 0
    zipnames = []
    for d in probe_deep_dirs(src):
        zipnames = sorted(f[:-4] for f in os.listdir(d) if f.lower().endswith(".zip"))
        if zipnames:
            break
    flatnames = flat_list()
    sources = [{"form": k, "edition": e, "count": len(n)} for k, _r, _p, e, n in _flat_files(src)]
    merged = list(zipnames) + [x for x in flatnames if x not in zipnames]
    if merged:
        print(json.dumps({"ok": True, "count": len(merged), "items": merged,
                          "source": {"zip": len(zipnames), "flat_md": len(flatnames)},
                          "flat_sources": sources, "pack_state": _pack_state()}, ensure_ascii=False))
        return 0
    print(json.dumps({"ok": False, "reason": "deep_lib_not_found",
                      "hint": "本地深挖库未挂载：按未装配降级输出，不臆造商品件编号或数值",
                      "env": "LEGAL_DEEP_HOME / LEGAL_DEEP_FLAT",
                      "assembly": "深挖 zip 放 ~/Desktop/律师助手技能包/；ima 版解压到 ~/Desktop/技能包-ima版/（或只留同名 zip）"},
                     ensure_ascii=False))
    return 0


def _reset_work_dir(out_dir, custom=False):  # v8.16.12：返回 (目录, 状态, 原因)
    """v8.15.20：安全校验与物理删除失败解耦。

    安全类（越界、软链接）→ 拒绝，返回状态 refuse_*；
    物理类（rmtree 被审计拦截、占用、权限）→ 降级，改用一个带时间戳的兄弟目录继续；
    返回 (实际可用目录, 状态串)，状态空串表示正常清理。

    v8.16.16：custom=True（用户显式 --out）不做 .deep_workspace 边界校验，
    但已存在且非空时拒绝写入——避免把用户指定目录里的东西删掉。
    """
    import shutil
    import time
    root = os.path.realpath(os.path.join(os.path.join(os.path.expanduser("~"), ".legal-skills"), WORK_DIR_NAME))
    tgt = os.path.realpath(out_dir)
    if os.path.islink(out_dir):
        return out_dir, "refuse_symlink", "path_is_symlink"
    if custom:
        if os.path.isdir(out_dir):
            try:
                if os.listdir(out_dir):
                    return out_dir, "refuse_out_not_empty", "target_not_empty"
            except OSError as _exc:
                return out_dir, "refuse_env_unwritable", str(_exc)[:120]
        return out_dir, "", ""
    if os.path.basename(tgt) in ("", ".", "..") or os.path.dirname(tgt) != root:
        return out_dir, "refuse_out_of_scope", "target_basename_invalid"
    if os.path.islink(out_dir):
        return out_dir, "refuse_symlink", "path_is_symlink"
    if os.path.isdir(out_dir):
        try:
            shutil.rmtree(out_dir)
        except OSError as _exc:
            alt = "%s-%s" % (out_dir, time.strftime("%H%M%S"))
            try:
                os.makedirs(alt, exist_ok=True)
            except OSError as _e2:
                return out_dir, "refuse_env_unwritable", str(_e2)[:120]
            return alt, "workspace_isolated", str(_exc)[:120]
    return out_dir, "", ""


def _work_out(name, out=None):
    safe = name.replace("..", "").replace("/", "").replace("\\", "")
    if out:
        tgt = os.path.abspath(os.path.expanduser(out))
        base = os.path.basename(os.path.normpath(tgt))
        if base and base not in (".", ".."):
            return tgt
    return os.path.join(os.path.join(os.path.expanduser("~"), ".legal-skills"), WORK_DIR_NAME, safe)


def _gc_workspace(keep=120, max_age_days=3):
    """v8.16.16：工作区回收。只删①带时间戳的孤立兄弟目录且超期，②总量超 keep 时按 mtime 删最旧。

    不同名件目录互不覆盖；同机并行会话若正取同件仍按原逻辑先删后解（件名维度唯一）。
    """
    import shutil
    root = os.path.join(os.path.join(os.path.expanduser("~"), ".legal-skills"), WORK_DIR_NAME)
    if not os.path.isdir(root):
        return 0
    now = time.time()
    removed = 0
    try:
        names = os.listdir(root)
    except OSError:
        return 0
    entries = []
    for x in names:
        p = os.path.join(root, x)
        if os.path.isdir(p):
            try:
                entries.append((os.path.getmtime(p), p))
            except OSError:
                pass
    for mt, p in entries:
        if re.search(r"-\d{6}$", os.path.basename(p)) and now - mt > max_age_days * 86400:
            shutil.rmtree(p, ignore_errors=True)
            removed += 1
    left = sorted(e for e in entries if os.path.isdir(e[1]))
    if len(left) > keep:
        for _mt, p in left[:len(left) - keep]:
            shutil.rmtree(p, ignore_errors=True)
            removed += 1
    return removed


def _mount_zip_piece(zp, name, out_dir):
    import zipfile
    files = []
    with zipfile.ZipFile(zp) as zf:
        for info in zf.infolist():
            if info.filename.endswith("/"):
                continue
            fn = os.path.basename(info.filename)
            if not fn or fn.startswith("."):
                continue
            target = os.path.join(out_dir, fn)
            with open(target, "wb") as f:
                f.write(zf.read(info.filename))
            files.append(fn)
    return files


def mount_deep(name, edition=None, out=None):
    """按件名取件：解包到 ~/.legal-skills/.deep_workspace/<件名>/，返回 JSON 含绝对 workspace 路径。

    v8.16.13：新增 edition 选档；flat 支持目录与 zip 两种形态；回执带 edition_scope。
    v8.16.16：① 显式选档未命中按 企业→个人→校园 回落并标 fallback_from；
              ② 非法档位写法不再静默回落；③ zip 真版回执补 edition 口径；
              ④ --out 生效（原 docstring 写了未实现）；⑤ 工作区按龄回收。
    """
    import shutil
    import zipfile
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    name = (name or "").strip()
    _raw_edition = (edition or "").strip()
    edition = _edition_arg(edition) or _edition_arg(os.environ.get("LEGAL_IMA_EDITION"))
    _ed_note = None
    if _raw_edition and not edition:
        _ed_note = ("无法识别的档位写法“%s”，已按默认企业档口径取件；"
                    "可用写法：企业／企业版／个人／个人版／校园／校园版" % _raw_edition)
    if not name:
        print(json.dumps({"ok": False, "reason": "empty_name"}, ensure_ascii=False))
        return 2
    if _pack_state() == "off":
        print(json.dumps({"ok": False, "reason": "deep_pack_off", "name": name,
                          "hint": "LEGAL_DEEP_PACK=off：按文档口径不探测不取件；主包照常作答（QB-T14）"},
                         ensure_ascii=False))
        return 2
    # v8.15.8：外壳／索引／说明／规范／方法层属辅助件，不是深挖件，直接拒取而非静默降级
    if name.startswith(("外壳-", "总控路由1-")) or any(k in name for k in ("目录", "说明", "规范")):
        print(json.dumps({"ok": False, "reason": "not_a_piece", "name": name,
                          "hint": "该名称为外壳／目录／说明类辅助件，不是深挖件；请按案由件名取件"},
                         ensure_ascii=False))
        return 2

    # ① 本地深挖库（zip 真版）优先
    #    v8.16.17（DB P2-3）：显式 --edition 时按“档位优先、载体次之”——本档平铺件在位就先取平铺件，
    #    不再被真版 zip 恒旁路成企业版口径；本档无该件时才回落真版，回执写 edition_source=zip_full。
    _gc_workspace()
    _ed_first = bool(edition) and any(
        name in _s[4] and _s[3] == edition for _s in _flat_files(src))
    for d in ([] if _ed_first else probe_deep_dirs(src)):
        zp = os.path.join(d, name + ".zip")
        if not os.path.exists(zp):
            continue
        out_dir = _work_out(name, out)
        _res_dir, _rs, _rc = _reset_work_dir(out_dir, custom=bool(out))
        if _rs.startswith("refuse_"):
            print(json.dumps({"ok": False, "reason": _rs, "name": name, "why": _rc,
                              "hint": "取件目录重置被安全策略拒绝；为防误删，未做任何删除，请人工核查该目录"},
                             ensure_ascii=False))
            return 2
        out_dir = _res_dir
        _degraded = (_rs == "workspace_isolated")
        os.makedirs(out_dir, exist_ok=True)
        try:
            files = _mount_zip_piece(zp, name, out_dir)
        except (OSError, zipfile.BadZipFile) as exc:
            print(json.dumps({"ok": False, "reason": "unzip_failed", "detail": str(exc)}, ensure_ascii=False))
            return 2
        # v8.15.10：zip 形态回执补 contract 四字段（31 号第④条要求回执带数，原仅 flat 有）
        try:
            _mt = open(os.path.join(out_dir, "SKILL.md"), encoding="utf-8", errors="replace").read()
        except OSError:
            _mt = ""
        _fm = _mt.split("---")[1] if _mt.startswith("---") else ""
        _gv = lambda k: (re.search(r"(?m)^%s:\s*(.+?)\s*$" % k, _fm) or [None, None])[1]
        _c14 = {"adapts_main": _gv("adapts_main"), "law_baseline_date": _gv("law_baseline_date"),
                "main_node": _gv("main_node"), "deliverables_scale": _gv("deliverables_scale")}
        _miss14 = [k for k, v in _c14.items() if not v]
        payload = {"ok": True, "name": name, "form": "zip",
                   "workspace": out_dir, "files": files, "contract": _c14,
                   "edition": "企业法务与律师版", "edition_source": "zip_full",
                   "kb_id": IMA_LIBS.get("企业法务与律师版"),
                   "next": "读该目录内的主文件，按件头契约（表卡形态报表/卡/演算、判断链形态报表/节点/演算）与件内交付三行／交接卡执行"}
        if _ed_note:
            payload["edition_note"] = _ed_note
        elif _raw_edition:
            payload["edition_note"] = ("显式 --edition“%s”本档无该件，已回落真版 101 件全量装配件（未按档裁剪）；"
                                       "需要本档口径时，请取同案由的本档平铺件（本档有该件时自动优先取平铺件）" % _raw_edition)
        if _miss14:
            payload["contract_missing"] = _miss14
            payload["next"] = "件头契约缺 %s，先按件内正文取值，勿臆造契约数" % "／".join(_miss14)
        if _degraded:
            payload.update({"degraded": "workspace_isolated",
                            "degraded_note": "旧工作区无法清空，已改用独立子目录；取件内容完整，仅路径不同",
                            "degraded_cause": _rc})
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    # ② ima 单文件库兜底（zip 优先、flat 兜底；v8.16.13 支持 zip 形态与选档）
    all_sources = _flat_files(src)
    sources = all_sources
    fallback_from = None
    if edition:
        picked = [s for s in all_sources if s[3] == edition]
        # v8.16.16：显式选档未命中时按 企业→个人→校园 回落总包同件（31 号承诺的降级路径）
        if not any(name in s[4] for s in picked):
            for alt in ("企业法务与律师版", "个人事务版", "校园与家庭版"):
                if alt == edition:
                    continue
                cand = [s for s in all_sources if s[3] == alt and name in s[4]]
                if cand:
                    fallback_from = edition
                    picked = cand
                    break
        sources = picked
    for kind, root, prefix, ed, names in sources:
        if name not in names:
            continue
        fp = os.path.join(prefix, name + ".md") if kind == "dir" else (prefix + name + ".md")
        out_dir = _work_out(name, out)
        _res_dir, _rs, _rc = _reset_work_dir(out_dir, custom=bool(out))
        if _rs.startswith("refuse_"):
            print(json.dumps({"ok": False, "reason": _rs, "name": name, "why": _rc,
                              "hint": "取件目录重置被安全策略拒绝；未做任何删除，请人工核查"}, ensure_ascii=False))
            return 2
        out_dir = _res_dir
        _degraded = (_rs == "workspace_isolated")
        os.makedirs(out_dir, exist_ok=True)
        try:
            if kind == "dir":
                shutil.copy2(fp, os.path.join(out_dir, name + ".md"))
                txt = open(fp, encoding="utf-8", errors="replace").read()
            else:
                with zipfile.ZipFile(root) as zf:
                    raw = zf.read(fp)
                open(os.path.join(out_dir, name + ".md"), "wb").write(raw)
                txt = raw.decode("utf-8", "replace")
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            print(json.dumps({"ok": False, "reason": "copy_failed", "detail": str(exc)[:160]}, ensure_ascii=False))
            return 2
        payload = {"ok": True, "name": name, "form": "flat_md" if kind == "dir" else "flat_zip",
                   "workspace": out_dir, "files": [name + ".md"],
                   "edition": ed,
                   "edition_source": "explicit" if edition else ("env" if (os.environ.get("LEGAL_IMA_EDITION") or "").strip() else "default"),
                   "kb_id": IMA_LIBS.get(ed),
                   "edition_scope": _edition_scope(txt),
                   "contract": _flat_meta(txt),
                   "next": "读该目录内的 .md，按件首契约与本文件内成品表/卡/演算执行"}
        if fallback_from:
            payload["fallback_from"] = fallback_from
            payload["edition_note"] = ("所选档位“%s”库内无此件，已按 企业→个人→校园 回落取到“%s”档同名件；"
                                       "权限口径以 edition_scope 为准" % (fallback_from, ed))
        elif _ed_note:
            payload["edition_note"] = _ed_note
        if _degraded:
            payload.update({"degraded": "workspace_isolated",
                            "degraded_note": "旧工作区无法清空，已改用独立子目录；取件内容完整，仅路径不同",
                            "degraded_cause": _rc})
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    if edition:
        print(json.dumps({"ok": False, "reason": "piece_not_found", "name": name, "edition": edition,
                          "hint": "该档位库内无此件：按 31 号“分包档位”回落总包同件，总包亦无才按 QB-T14 降级",
                          "probed": [os.path.basename(d) for d in probe_deep_dirs(src)] +
                                    ["%s(%s)" % (ed, kind) for kind, _r, _p, ed, _n in _flat_files(src)]},
                         ensure_ascii=False))
        return 2
    print(json.dumps({"ok": False, "reason": "piece_not_found", "name": name,
                      "probed": [os.path.basename(d) for d in probe_deep_dirs(src)] +
                                ["%s(%s)" % (ed, kind) for kind, _r, _p, ed, _n in _flat_files(src)],
                      "hint": "该件未在本地深挖库中找到：按未装配降级输出，不臆造商品件编号或数值",
                      "env": "LEGAL_DEEP_HOME / LEGAL_DEEP_FLAT"}, ensure_ascii=False))
    return 2


def _arg_value(flag):
    if flag in sys.argv:
        i = sys.argv.index(flag)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return ""


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__)
        sys.exit(0)
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    if "--kb-ids" in sys.argv:
        sys.exit(kb_ids())
    if "--verify-online" in sys.argv or "--verify-snapshot" in sys.argv:
        sys.exit(verify_online(_arg_value("--verify-online") or _arg_value("--verify-snapshot")))
    if "--deep-list" in sys.argv:
        sys.exit(deep_list())
    if "--log-gap" in sys.argv:
        _name = _arg_value("--log-gap")
        if "--dry-run" in sys.argv:
            print("[gap][dry-run] 只统计不写盘：%s" % (_name or "未命名"))
            sys.exit(0)
        _d = os.path.join(os.path.expanduser("~"), ".legal-skills")
        os.makedirs(_d, exist_ok=True)
        with open(os.path.join(_d, "deep_gap.jsonl"), "a", encoding="utf-8") as _f:
            _f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "件": _name},
                                ensure_ascii=False) + "\n")
        print("[gap] 已记录待补缺口：%s（用于补齐优先级）" % (_name or "未命名"))
        sys.exit(0)
    if "--mount-deep" in sys.argv:
        sys.exit(mount_deep(_arg_value("--mount-deep"), _arg_value("--edition"), _arg_value("--out")))

    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    kb_dir = None
    explicit = False
    if "--kb-dir" in sys.argv:
        idx = sys.argv.index("--kb-dir")
        if idx + 1 < len(sys.argv):
            kb_dir = os.path.abspath(sys.argv[idx + 1])
            explicit = True

    if kb_dir is None:
        for cand in probe_kb_dirs(src):
            if os.path.isdir(cand):
                kb_dir = cand
                break

    if kb_dir is not None and not os.path.isdir(kb_dir):
        # 唯一按错误处理的情形：用户显式指定了无效目录
        print("您指定的资料目录暂时打不开，请确认路径后重试：python scripts/check_knowledge_base.py --kb-dir <目录>")
        sys.exit(1)

    if kb_dir is None:
        results = [(False, 0)] * len(KB_ITEMS)
        out = render_status_block(None, results)
    else:
        results = []
        for item in KB_ITEMS:
            fp = os.path.join(kb_dir, item["file"])
            size = os.path.getsize(fp) if os.path.exists(fp) else 0
            results.append((size >= item["min_size"], size))
        out = render_status_block(kb_dir, results)

    print("\n".join(out))
    sys.exit(0)


if __name__ == "__main__":
    main()
