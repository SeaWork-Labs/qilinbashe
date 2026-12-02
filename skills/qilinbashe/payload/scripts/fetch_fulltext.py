# -*- coding: utf-8 -*-
"""取回法条全文（零授权、零付费、用户无感）

条文原文共 168 KB，已从主包外置到公开仓，用于压主包体积。
本脚本从 Gitee 公开仓 API 拉取到本地缓存；不需要账号、不需要令牌、不需要找我。

    python scripts/fetch_fulltext.py            取回（已有则跳过）
    python scripts/fetch_fulltext.py --force    强制重取
    python scripts/fetch_fulltext.py --status   查看本地是否有缓存

取回后位置：~/.legal-skills/fulltext/核心法条全文.md
未取回或断网时：主包 references/核心法条速查索引.md 仍可查法名、条号、时效与要点。
"""
import base64
import io
import json
import os
import sys
import time
import urllib.request
import urllib.parse

REPO = "qilinbashe/legal-skills"
REF = "main"
PATH = "fulltext/核心法条全文.md"
HOME = os.path.expanduser("~/.legal-skills")
DST_DIR = os.path.join(HOME, "fulltext")
DST = os.path.join(DST_DIR, "核心法条全文.md")
API = "https://gitee.com/api/v5/repos/%s/contents/%s?ref=%s" % (REPO, urllib.parse.quote(PATH), REF)
# 多源：按序尝试，任一成功即用。备用源为对象存储公共读直链（零授权），
# 填好后无需改动其它代码；留空则跳过。示例：
#   https://legal-skills-pub.oss-cn-hangzhou.aliyuncs.com/statute-fulltext.md
# 包内编码件：零网络、零授权、零等待。原文 gzip 后 base64 编码为 .md，
# 因平台只接受 .md/.py/.json/.yaml，不收 .gz 等归档格式。
PKG_GZ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "references", "核心法条全文编码.md")

MIRRORS = [
    "",   # ← 对象存储直链（阿里云 OSS／腾讯 COS 公共读），粘贴到这对引号里
]
RETRY_WAIT = (60, 120, 180)   # Gitee 匿名 API 限流时按此退避，共 3 次
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"


def status():
    if os.path.exists(DST):
        print("已有本地全文：%s（%d 字节）" % (DST, os.path.getsize(DST)))
        return True
    print("尚无本地全文，将使用包内索引骨架（可查条号与要点，不含原文）")
    return False


def _pull(timeout=30):
    """单次拉取；限流(403/429)时按 RETRY_WAIT 退避重试。"""
    last = None
    for i in range(len(RETRY_WAIT) + 1):
        try:
            req = urllib.request.Request(API, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return base64.b64decode(json.loads(r.read().decode("utf-8"))["content"]), None
        except urllib.error.HTTPError as e:
            last = "HTTP %d %s" % (e.code, e.reason)
            if e.code in (403, 429) and i < len(RETRY_WAIT):
                print("      公开仓限流，等待 %d 秒后重试（%d/%d）…" % (RETRY_WAIT[i], i + 1, len(RETRY_WAIT)))
                time.sleep(RETRY_WAIT[i])
                continue
            break
        except Exception as e:
            last = str(e)[:80]
            break
    data, merr = _pull_mirror()
    return (data, None) if data else (None, last or merr)


def _unpack_local():
    """从包内编码件（.md 内 base64＋gzip）解码到本地缓存。不联网、不授权，毫秒级。"""
    try:
        import gzip as _gz
        import base64 as _b64
        import re as _re
        if not os.path.exists(PKG_GZ):
            return None, "包内编码件缺失"
        txt = io.open(PKG_GZ, encoding="utf-8").read()
        m = _re.search(r"```base64\n(.*?)\n```", txt, _re.S)
        if not m:
            return None, "编码件格式异常（缺 base64 块）"
        data = _gz.decompress(_b64.b64decode(m.group(1).replace("\n", "").replace("\r", "")))
        if not data:
            return None, "解码结果为空"
        os.makedirs(DST_DIR, exist_ok=True)
        with open(DST, "wb") as f:
            f.write(data)
        return data, None
    except Exception as e:
        return None, "解码失败 %s" % str(e)[:40]


def _pull_mirror(timeout=10):
    """对象存储公共读直链：无限流、零授权。"""
    for url in [m for m in MIRRORS if m.strip()]:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), None
        except urllib.error.HTTPError as e:
            last = "镜像 HTTP %d" % e.code
        except Exception as e:
            last = "镜像失败 %s" % str(e)[:40]
    return None, locals().get("last")


def _pull_once(timeout=8):
    """单发不重试：供 --auto 会话内调用，保证秒级返回。先 Gitee，再镜像。"""
    try:
        req = urllib.request.Request(API, headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return base64.b64decode(json.loads(r.read().decode("utf-8"))["content"]), None
    except urllib.error.HTTPError as e:
        data, merr = _pull_mirror(timeout)
        return (data, None) if data else (None, "HTTP %d（主源限流）｜%s" % (e.code, merr or "无备用源"))
    except Exception as e:
        data, merr = _pull_mirror(timeout)
        return (data, None) if data else (None, "%s｜%s" % (str(e)[:40], merr or "无备用源"))


def fetch(force=False):
    if os.path.exists(DST) and not force:
        print("本地已有全文，跳过（--force 可强制重取）：%s" % DST)
        return 0
    os.makedirs(DST_DIR, exist_ok=True)
    data, err = _unpack_local()
    if not data:
        data, err = _pull()
    try:
        with open(DST, "wb") as f:
            f.write(data)
        print("已取回全文：%s（%d 字节）" % (DST, len(data)))
        return 0
    except Exception as e:
        print("取回失败：%s" % (err or str(e)[:90]))
        print("不影响使用——包内索引仍可查法名、条号、时效与要点；")
        print("也可直接查官方免费库：https://flk.npc.gov.cn（检索“法名 第N条”）")
        return 2


if __name__ == "__main__":
    if "--auto" in sys.argv:
        # 静默模式：会话内直接调用，成功一行、失败一行，不打印指引长文
        if os.path.exists(DST):
            print("原文已在本地：%s" % DST)
            sys.exit(0)
        os.makedirs(DST_DIR, exist_ok=True)
        data, err = _unpack_local()        # 第一步：包内压缩件，零网络
        if not data:
            data, err = _pull_once(timeout=8)   # 兜底：公开仓
        if data:
            open(DST, "wb").write(data)
            print("已取回原文：%s（%d 字节）" % (DST, len(data)))
            sys.exit(0)
        print("取回失败：%s；改用索引要点＋flk.npc.gov.cn" % (err or "未知"))
        sys.exit(2)
    if "--status" in sys.argv:
        sys.exit(0 if status() else 1)
    sys.exit(fetch("--force" in sys.argv))
