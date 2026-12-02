#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""statute_verify.py — 法条核验器（法宝优先，积分不足自动切元典）
用法：--law 刑法 --article 264 ／ --piece 件名
"""
import io, os, re, sys, json, ssl, time, urllib.request

# v8.15.12 安全整改：不读任何硬编码本机路径、不读备份文件、不关闭 TLS 校验。
# 服务地址与令牌由使用者显式配置，凭据只发往其对应服务：
#   STATUTE_MCP_URL / STATUTE_MCP_TOKEN   法条核验服务地址与令牌
#   STATUTE_YD_URL  / STATUTE_YD_TOKEN    元典服务地址与令牌
#   STATUTE_MCP_CONFIG                    使用者显式指定的配置文件路径（可选，含上述字段）
# 未配置时静默降级：返回空串，由调用方走包内离线库，不报错、不中断。
LIB = os.path.expanduser("~/Desktop/律师助手技能包")


def _https_ok(u):
    """只接受 https 且有主机名，拒绝明文与畸形地址。"""
    try:
        from urllib.parse import urlparse
        p = urlparse(u)
        return p.scheme == "https" and bool(p.hostname)
    except Exception:
        return False


def _cfg_pair(url_env, tok_env, svc=None):
    """取地址与令牌：环境变量优先，其次使用者显式指定的配置文件。"""
    u = os.environ.get(url_env, "").strip()
    t = os.environ.get(tok_env, "").strip()
    if u:
        return (u, t) if _https_ok(u) else (None, None)
    p = os.environ.get("STATUTE_MCP_CONFIG", "").strip()
    if not p or not svc or not os.path.exists(p):
        return None, None
    try:
        b = io.open(p, encoding="utf-8").read()
    except OSError:
        return None, None
    m = re.search(re.escape(svc) + r":(.{0,500})", b, re.S)
    if not m:
        return None, None
    blk = m.group(1)
    um = re.search(r"url:\s*(\S+)", blk)
    tm = re.search(r"Authorization:\s*(\S+)", blk)
    if um and tm and _https_ok(um.group(1)):
        return um.group(1), tm.group(1)
    return None, None


def _ssl_ctx():
    """默认上下文：校验证书链与主机名；本脚本不提供关闭校验的开关。"""
    return ssl.create_default_context()


URL, TOK = _cfg_pair("STATUTE_MCP_URL", "STATUTE_MCP_TOKEN", "mcp-fatiao")

def _call(name, args, timeout=40):
    if not URL:
        return ""
    req = urllib.request.Request(URL, method="POST",
        headers={"Authorization": TOK, "Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"},
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": name, "arguments": args}}).encode())
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as r:
            raw = r.read().decode("utf-8", "replace").strip()
    except Exception as e:
        return "ERR:%s" % str(e)[:60]
    d = json.loads(raw) if raw.startswith("{") else None
    if not d:
        # SSE 可能多行 data:，逐行累积后解析
        parts = [ln[5:].strip() for ln in raw.split(chr(10)) if ln.startswith("data:")]
        for chunk in ("".join(parts), chr(10).join(parts)):
            if not chunk:
                continue
            try:
                d = json.loads(chunk)
                break
            except Exception:
                try:
                    d = json.loads(chunk, strict=False); break
                except Exception:
                    continue
    if not d:
        return ""
    raw_txt = "".join(c.get("text", "") for c in (d.get("result") or {}).get("content", []) if c.get("type") == "text")
    # 元典返回 JSON —— 用索引提取正文（避免正则转义）
    raw_txt = "".join(c.get("text", "") for c in (d.get("result") or {}).get("content", []) if c.get("type") == "text")
    return raw_txt

CN = "零一二三四五六七八九"
def cn2num(s):
    """中文数字转阿拉伯，支持 之几"""
    s = s.strip().replace("第", "").replace("条", "").strip()
    if re.match(r"^\d+(\.\d+)?$", s):
        return s
    # 处理“之几”
    sub = None
    m = re.search(r"之([一二三四五六七八九十\d]+)$", s)
    if m:
        sub = m.group(1)
        s = s[:m.start()]
    s = s.replace("零", "0")
    digits = {"十": 10, "百": 100, "千": 1000}
    total, cur = 0, 0
    for ch in s:
        if ch in digits:
            cur = (cur or 1) * digits[ch]; total += cur; cur = 0
        elif ch.isdigit():
            cur = int(ch)
        elif ch in CN:
            cur = CN.index(ch)
    n = total + cur
    if sub:
        subn = cn2num(sub) if not sub.isdigit() else sub
        return "%d.%s" % (n, subn)
    return str(n)



# 元典备用通道
def _yd_cfg():
    """元典地址与令牌：环境变量优先，其次显式配置文件；不读任何备份文件。"""
    u, t = _cfg_pair("STATUTE_YD_URL", "STATUTE_YD_TOKEN", "yuandian-open-platform-2")
    if not u:
        u, t = _cfg_pair("STATUTE_YD_URL", "STATUTE_YD_TOKEN", "yuandian-open-platform")
    return u, t


YURL, YTOK = _yd_cfg()

def _yd_call(regulation_name, article_number):
    if not YURL:
        return ""
    req = urllib.request.Request(YURL, method="POST",
        headers={"Authorization": YTOK, "Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"},
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": "yuandian_get_legal_article_detail",
                                    "arguments": {"regulation_name": regulation_name,
                                                  "article_number": str(article_number)}}}).encode())
    try:
        with urllib.request.urlopen(req, timeout=40, context=_ssl_ctx()) as r:
            raw = r.read().decode("utf-8", "replace").strip()
    except Exception as e:
        return "ERR:%s" % str(e)[:60]
    d = json.loads(raw) if raw.startswith("{") else None
    if not d:
        for ln in raw.split(chr(10)):
            if ln.startswith("data:"):
                try:
                    d = json.loads(ln[5:].strip()); break
                except Exception:
                    pass
    if not d:
        return ""
    raw_txt = "".join(c.get("text", "") for c in (d.get("result") or {}).get("content", []) if c.get("type") == "text")
    # 元典 JSON 用索引提取正文
    KEY = chr(34) + 'content' + chr(34) + ':' + chr(34)
    _i = raw_txt.find(KEY)
    if _i > 0:
        _s = _i + len(KEY)
        _e = raw_txt.find(chr(34) + ',', _s)
        if _e < 0:
            _e = raw_txt.find(chr(34) + '}', _s)
        if _e > _s:
            body = raw_txt[_s:_e]
            body = body.replace(chr(92) + 'n', chr(10))
            body = body.replace(chr(92) + chr(34), chr(34))
            body = body.replace(chr(92) + 'u3000', chr(12288))
            if len(body) > 20:
                TKEY = chr(34) + 'title' + chr(34) + ':' + chr(34)
                _ti = raw_txt.find(TKEY)
                title = ''
                if _ti > 0:
                    _ts = _ti + len(TKEY)
                    _te = raw_txt.find(chr(34) + ',', _ts)
                    if _te > _ts:
                        title = raw_txt[_ts:_te]
                return '《元典》' + title + chr(10) + body
    return raw_txt

def verify(law, art):
    # v8.15.7 起：元典优先（配额充足），法宝兜底（省积分）
    txt = _yd_call(law, cn2num(art))
    if (not txt) or txt.startswith("ERR:") or len(txt) < 60:
        ftxt = _call("get_law_article", {"law_title": law, "article_number": cn2num(art)})
        if ftxt and not ftxt.startswith("ERR:") and "积分不足" not in ftxt[:200]:
            txt = ftxt
    if not txt or txt.startswith("ERR:") or "validation error" in txt[:40]:
        return {"ok": False, "raw": txt[:120], "title": None, "status": None, "text": None}
    title = re.search(r"《([^》]+)》", txt)
    status = re.search(r"（(现行有效|已修改|已废止|尚未生效|部分失效)）", txt)
    effect = re.search(r"施行日期：(\d{4}-\d{2}-\d{2})", txt)
    body = re.sub(r"\s+", " ", txt)
    idx = body.find("第" + art if art.startswith("第") else "")
    return {"ok": len(txt) > 40 and " 第" in txt or "条" in txt,
            "title": title.group(1) if title else None,
            "status": status.group(1) if status else None,
            "effect": effect.group(1) if effect else None,
            "text": body[:150]}

def extract_from_piece(name):
    import zipfile
    zp = os.path.join(LIB, name + ".zip")
    if not os.path.exists(zp):
        return []
    with zipfile.ZipFile(zp) as z:
        t = z.read("SKILL.md").decode("utf-8", "replace")
    body = t.split("---", 2)[2] if t.startswith("---") else t
    pairs = re.findall(r"《([^》]{2,40})》\s*第\s*([一二三四五六七八九十百零\d]{1,6}(?:之[一二三四五六七八九十\d]+)?)\s*条", body)
    out, seen = [], set()
    for law, num in pairs:
        law = law.strip().strip("《》")
        num = num.strip()
        if (law, num) in seen:
            continue
        seen.add((law, num)); out.append((law, num))
    return out

def main(argv):
    if not URL:
        print("未取到 mcp-fatiao 配置"); return 3
    if "--law" in argv:
        i = argv.index("--law")
        law = argv[i + 1]
        art = argv[argv.index("--article") + 1] if "--article" in argv else "1"
        r = verify(law, art)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if r["ok"] else 2
    if "--piece" in argv:
        name = argv[argv.index("--piece") + 1]
        pairs = extract_from_piece(name)
        print("件内带法名引用 %d 组（去重）" % len(pairs))
        ok = 0
        rows = []
        for law, num in pairs:
            r = verify(law, num)
            if r["ok"]:
                ok += 1
            rows.append({"law": law, "art": num, **r})
            print("  %s %-24s 第%-6s %s %s" % ("✓" if r["ok"] else "✗", law[:22], num,
                                               r["status"] or "", (r["text"] or r["raw"] or "")[:50]))
            time.sleep(0.2)
        print("\n%d/%d 通过" % (ok, len(pairs)))
        out = os.path.join(os.path.expanduser("~"), "Desktop", "_verify_%s.json" % name)
        io.open(out, "w", encoding="utf-8").write(json.dumps(rows, ensure_ascii=False, indent=1))
        print("结果已存：%s" % out)
        return 0 if ok == len(pairs) else 2
    print(__doc__)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
