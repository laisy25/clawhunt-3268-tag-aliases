"""真实 HTTP 往返演示：起 uvicorn 之后跑本脚本，把每一步请求/响应写进 evidence/live-run.txt。

覆盖四条验收与两条边界：
  1) 别名与同字典内其他标签名称重复 → 409（第一条验收）
  2) normalize 把别名映射到标准标签（第二条验收）
  3) 16 个别名 → 422（第三条验收）
  4) 覆盖式更新、删除别名后可被别的标签使用、跨字典互不影响

用法：
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8018   （另开一个终端）
    python scripts/http_demo.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
BASE_URL = os.environ.get("DEMO_BASE_URL", "http://127.0.0.1:8018")
HEADERS = {
    "X-Org-Id": "11111111-1111-1111-1111-111111111111",
    "X-Site-Id": "22222222-2222-2222-2222-222222222222",
    "X-Actor": "demo",
}

lines: list[str] = []


def log(text: str = "") -> None:
    lines.append(text)
    print(text)


def show(label: str, response: httpx.Response) -> Any:
    log(f"{label}")
    log(f"  {response.request.method} {response.request.url} -> {response.status_code}")
    if response.request.content:
        log(f"  request: {response.request.content.decode('utf-8')}")
    try:
        payload = response.json()
    except ValueError:  # pragma: no cover - 正常情况不会走到
        log(f"  response: {response.text[:400]}")
        return None
    log(f"  response: {json.dumps(payload, ensure_ascii=False)[:800]}")
    log()
    return payload


def main() -> None:
    # trust_env=False：本机若有 HTTP(S)_PROXY 环境变量，不能让它接管回环请求
    with httpx.Client(base_url=BASE_URL, headers=HEADERS, timeout=20.0, trust_env=False) as api:
        health = show("0) 健康检查", api.get("/healthz"))
        assert health and health["database"] == "ok"

        space = show(
            "1) 建字典「空间资源」",
            api.post("/api/taxonomy/dictionaries", json={"code": "SPACE", "name": "空间资源"}),
        )
        policy = show(
            "2) 建字典「政策服务」",
            api.post("/api/taxonomy/dictionaries", json={"code": "POLICY", "name": "政策服务"}),
        )

        lease = show(
            "3) 建标签「场地租赁」",
            api.post(
                "/api/taxonomy/tags",
                json={"dictionary_id": space["id"], "name": "场地租赁"},
            ),
        )
        policy_tag = show(
            "4) 建标签「政策申报」",
            api.post(
                "/api/taxonomy/tags",
                json={"dictionary_id": space["id"], "name": "政策申报"},
            ),
        )
        subsidy = show(
            "5) 建标签「补贴申请」（另一个字典）",
            api.post(
                "/api/taxonomy/tags",
                json={"dictionary_id": policy["id"], "name": "补贴申请"},
            ),
        )

        updated = show(
            "6) PUT 别名：场地租赁 ← 场地出租 / 会议室租赁",
            api.put(
                f"/api/taxonomy/tags/{lease['id']}/aliases",
                json={"aliases": ["场地出租", "会议室租赁"]},
            ),
        )
        assert updated["aliases"] == ["场地出租", "会议室租赁"]

        show(
            "7) 验收①：给「场地租赁」加别名「政策申报」（撞别的标签名）→ 期望 409",
            api.put(
                f"/api/taxonomy/tags/{lease['id']}/aliases",
                json={"aliases": ["场地出租", "政策申报"]},
            ),
        )

        show(
            "8) 验收①：加别名「补贴申请」但那是别的字典的标签 → 期望 200（字典内独立）",
            api.put(
                f"/api/taxonomy/tags/{lease['id']}/aliases",
                json={"aliases": ["场地出租", "会议室租赁", "补贴申请"]},
            ),
        )

        show(
            "9) 验收②：normalize(\"场地出租\") → 期望 matched=true、name=场地租赁",
            api.post(
                "/api/taxonomy/normalize",
                json={"dictionary_id": space["id"], "text": "场地出租"},
            ),
        )
        show(
            "10) 验收②：normalize(\"客户想找 会议室租赁 两周\") → 期望走包含匹配",
            api.post(
                "/api/taxonomy/normalize",
                json={"dictionary_id": space["id"], "text": "客户想找 会议室租赁 两周"},
            ),
        )
        show(
            "11) 验收②：normalize(\"食堂承包\") → 期望 matched=false",
            api.post(
                "/api/taxonomy/normalize",
                json={"dictionary_id": space["id"], "text": "食堂承包"},
            ),
        )

        show(
            "12) 验收③：一次提交 16 个别名 → 期望 422 too_many_aliases",
            api.put(
                f"/api/taxonomy/tags/{lease['id']}/aliases",
                json={"aliases": [f"别称{i}" for i in range(16)]},
            ),
        )
        show(
            "13) 边界：单个 21 字别名 → 期望 422 alias_too_long",
            api.put(
                f"/api/taxonomy/tags/{lease['id']}/aliases",
                json={"aliases": ["场" * 21]},
            ),
        )
        show(
            "14) 覆盖式更新：只留「场地短租」→ 期望旧别名全部消失",
            api.put(
                f"/api/taxonomy/tags/{lease['id']}/aliases",
                json={"aliases": ["场地短租"]},
            ),
        )
        show(
            "15) 归一：旧别名「场地出租」→ 期望 matched=false（别名已被覆盖删除）",
            api.post(
                "/api/taxonomy/normalize",
                json={"dictionary_id": space["id"], "text": "场地出租"},
            ),
        )
        show(
            "16) 释放后的别名可以给别的标签：政策申报 ← 场地出租 → 期望 200",
            api.put(
                f"/api/taxonomy/tags/{policy_tag['id']}/aliases",
                json={"aliases": ["场地出租"]},
            ),
        )
        show(
            "17) 搜索命中别名：q=场地出租 → 期望返回政策申报",
            api.get("/api/taxonomy/tags", params={"dictionary_id": space["id"], "q": "场地出租"}),
        )
        show(
            "18) 同一别名在另一个字典仍然可用：补贴申请 ← 场地出租 → 期望 200",
            api.put(
                f"/api/taxonomy/tags/{subsidy['id']}/aliases",
                json={"aliases": ["场地出租"]},
            ),
        )

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "live-run.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {(EVIDENCE / 'live-run.txt').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
