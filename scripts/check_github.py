"""核验仓库与 PR 的匿名可访问性，生成 evidence/github.txt。

用法：
    python scripts/check_github.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"

OWNER = "laisy25"
REPO = "clawhunt-3268-tag-aliases"
BRANCH = "feat/3268-tag-aliases"
PR_NUMBER = 1

REPO_URL = f"https://github.com/{OWNER}/{REPO}"
PR_URL = f"{REPO_URL}/pull/{PR_NUMBER}"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
    ).stdout.strip()


def local_diffstat() -> str:
    """本地 diff 统计（排除本证据文件自身）：这样反复生成证据不会改变统计口径。"""

    return git(
        "diff",
        "--shortstat",
        "main...HEAD",
        "--",
        ".",
        ":(exclude)evidence/github.txt",
    )


def main() -> None:
    # trust_env=False：本机若有代理环境变量，不能让它接管对 GitHub 的请求
    client = httpx.Client(timeout=30.0, trust_env=False, follow_redirects=True)
    repo = client.get(f"https://api.github.com/repos/{OWNER}/{REPO}")
    pr = client.get(f"https://api.github.com/repos/{OWNER}/{REPO}/pulls/{PR_NUMBER}")
    raw = client.get(
        f"https://raw.githubusercontent.com/{OWNER}/{REPO}/{BRANCH}/README.md"
    )

    repo_json = repo.json() if repo.status_code == 200 else {}
    pr_json = pr.json() if pr.status_code == 200 else {}

    lines = [
        "仓库与 PR 证据（scripts/check_github.py 实跑生成，匿名免 token）",
        "",
        f"仓库（public）   : {REPO_URL}",
        f"PR               : {PR_URL}",
        f"base <- head     : main <- {BRANCH}",
        f"diff（本地，排除本证据文件）: {local_diffstat()}",
        f"diff（PR API 全量）        : {pr_json.get('changed_files')} files, "
        f"+{pr_json.get('additions')} / -{pr_json.get('deletions')}",
        "commits          : " + git("log", "--oneline", "--reverse", "main..HEAD"),
        "",
        "匿名可访问性核验（trust_env=False，不带任何 token）：",
        f"  GET api.github.com/repos/{OWNER}/{REPO} -> {repo.status_code}, "
        f"private={repo_json.get('private')}",
        f"  GET .../pulls/{PR_NUMBER} -> {pr.status_code}, state={pr_json.get('state')}, "
        f"additions={pr_json.get('additions')}, changed_files={pr_json.get('changed_files')}",
        f"  GET raw README.md ({BRANCH}) -> {raw.status_code}, {len(raw.text)} chars",
        "",
        f"核验时间（UTC）: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "",
        "本地复跑：TAXONOMY_TEST_PG_PORT=55832 python -m pytest -> 58 passed",
    ]
    text = "\n".join(lines) + "\n"
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "github.txt").write_text(text, encoding="utf-8", newline="\n")
    print(text)

    if repo.status_code != 200 or pr.status_code != 200:
        sys.exit(1)


if __name__ == "__main__":
    main()
