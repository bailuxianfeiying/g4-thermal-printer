#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""检查仓库里所有 Markdown 的相对链接与标题锚点是否有效。

用途：目录调整、文档改名之后跑一遍，确保没有死链。

用法：
    python tools/check_links.py            # 检查整个仓库
    python tools/check_links.py --verbose  # 打印每一条通过的链接

退出码：0 全部有效；1 存在坏链。
"""
import io
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# [文本](目标) 或 ![alt](目标)；目标里不允许出现右括号
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")
FENCE_RE = re.compile(r"^```.*?^```", re.S | re.M)


def slug(text):
    """GitHub 风格的标题锚点：小写、去标点、空格转连字符。"""
    s = text.strip().lower()
    s = s.replace("`", "")
    s = re.sub(r"\*\*|__|\*", "", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = "".join(ch for ch in s if ch.isalnum() or ch in (" ", "-", "_"))
    return s.replace(" ", "-")


def anchors(path):
    """收集一个 Markdown 文件里所有标题的锚点。"""
    try:
        s = io.open(path, encoding="utf-8", newline="").read()
    except (OSError, UnicodeDecodeError):
        return set()
    s = FENCE_RE.sub("", s)          # 代码块里的 # 不算标题
    out = set()
    for line in s.split("\n"):
        m = re.match(r"^\s{0,3}(#{1,6})\s+(.*?)\s*$", line)
        if m:
            out.add(slug(m.group(2)))
    return out


def main():
    verbose = "--verbose" in sys.argv
    mds = []
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "work")]
        for f in files:
            if f.endswith(".md"):
                mds.append(os.path.join(root, f))
    mds.sort()

    bad, total, checked_anchor = [], 0, 0
    anchor_cache = {}

    for md in mds:
        rel_md = os.path.relpath(md, REPO).replace("\\", "/")
        s = io.open(md, encoding="utf-8", newline="").read()
        s = FENCE_RE.sub("", s)
        for m in LINK_RE.finditer(s):
            target = m.group(1)
            if re.match(r"^(https?:|mailto:|tel:|data:)", target):
                continue
            total += 1
            path_part, _, frag = target.partition("#")
            if path_part:
                dst = os.path.normpath(os.path.join(os.path.dirname(md), path_part))
                if not os.path.exists(dst):
                    bad.append((rel_md, target, "文件不存在"))
                    continue
            else:
                dst = md
            if frag:
                if not dst.lower().endswith(".md"):
                    continue
                if dst not in anchor_cache:
                    anchor_cache[dst] = anchors(dst)
                checked_anchor += 1
                if frag.lower() not in anchor_cache[dst]:
                    bad.append((rel_md, target, "锚点不存在"))
                    continue
            if verbose:
                print("  ok  %-45s -> %s" % (rel_md, target))

    print("%d 个 Markdown，%d 条相对链接（其中 %d 条带锚点）" % (len(mds), total, checked_anchor))
    if bad:
        print("\n坏链 %d 条：" % len(bad))
        for src, target, why in bad:
            print("  [BAD] %-42s -> %-52s  %s" % (src, target, why))
        return 1
    print("全部有效")
    return 0


if __name__ == "__main__":
    sys.exit(main())
