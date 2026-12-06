"""证据采集：pytest 全量输出、PostgreSQL 版本、真实 DDL。

用法：
    set TAXONOMY_TEST_PG_PORT=55832
    python scripts/collect_evidence.py

输出（全部 UTF-8、LF）：
    evidence/tests.txt       pytest 全量输出（末行是 `56 passed`）
    evidence/pg-version.txt  PostgreSQL 版本与关键扩展状态
    evidence/pg-ddl.sql      四张表的列、约束、索引（从真实库读，不是手抄）
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"

PG = {
    "host": os.environ.get("TAXONOMY_TEST_PG_HOST", "127.0.0.1"),
    "port": int(os.environ.get("TAXONOMY_TEST_PG_PORT", "55832")),
    "user": os.environ.get("TAXONOMY_TEST_PG_USER", "postgres"),
}
DB_NAME = os.environ.get("TAXONOMY_TEST_DB", "taxonomy3268_test")

TABLES = ("taxonomy_dictionary", "taxonomy_tag", "taxonomy_tag_alias", "taxonomy_term")


def write(name: str, content: str) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    path = EVIDENCE / name
    path.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {path.relative_to(ROOT)} ({len(content)} chars)")


def collect_tests() -> None:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("TAXONOMY_TEST_PG_PORT", str(PG["port"]))
    proc = subprocess.run(
        [sys.executable, "-m", "pytest"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    write("tests.txt", output)
    if proc.returncode != 0:
        raise SystemExit(f"pytest 失败（exit {proc.returncode}），见 evidence/tests.txt")


def collect_test_summary() -> None:
    """用例清单：pytest --collect-only 的真实输出，按文件汇总条数。

    评审最烦「只给一个 passed 数字」，所以这里把每条用例的完整 id 都列出来。
    """

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("TAXONOMY_TEST_PG_PORT", str(PG["port"]))
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    lines = [line.strip() for line in ((proc.stdout or "") + (proc.stderr or "")).splitlines()]
    ids = [line for line in lines if line.startswith("tests/") and "::" in line]
    per_file: dict[str, int] = {}
    for node_id in ids:
        per_file[node_id.split("::")[0]] = per_file.get(node_id.split("::")[0], 0) + 1

    body = ["用例清单（由 scripts/collect_evidence.py 调用 pytest --collect-only -q 生成）", ""]
    for name, count in sorted(per_file.items()):
        body.append(f"{name}: {count} 条")
    body += ["", f"合计 {len(ids)} 条；全量执行结果见 tests.txt 末行 passed。", ""]
    body += ids
    write("tests-summary.txt", "\n".join(body) + "\n")


def collect_version() -> None:
    with psycopg.connect(dbname=DB_NAME, **PG) as conn, conn.cursor() as cur:
        cur.execute("SELECT version()")
        version = cur.fetchone()[0]
        cur.execute("SHOW server_encoding")
        encoding = cur.fetchone()[0]
        cur.execute(
            "SELECT datcollate, datctype, datlocprovider FROM pg_database WHERE datname = %s",
            (DB_NAME,),
        )
        collate, ctype, provider = cur.fetchone()
        cur.execute("SELECT current_database(), current_user")
        db, user = cur.fetchone()
    lines = [
        "PostgreSQL 实例信息（本机真实实例，测试与演示都跑在这个库上）",
        "",
        f"version        : {version}",
        f"server_encoding: {encoding}",
        f"lc_collate     : {collate}",
        f"lc_ctype       : {ctype}",
        f"locale_provider: {provider}",
        f"database       : {db}",
        f"user           : {user}",
        "",
        "说明：本单的别名唯一性与归一匹配都不依赖 pg_trgm；",
        "ctype=C 的实例上 pg_trgm 不产出汉字 trigram，所以没有引入该扩展。",
    ]
    write("pg-version.txt", "\n".join(lines) + "\n")


def collect_ddl() -> None:
    chunks: list[str] = [
        "-- 由 scripts/collect_evidence.py 从真实 PostgreSQL 库读出，非手工编写。",
        f"-- database: {DB_NAME}",
        "",
    ]
    with psycopg.connect(dbname=DB_NAME, **PG) as conn, conn.cursor() as cur:
        for table in TABLES:
            cur.execute(
                """
                SELECT column_name, data_type, is_nullable, column_default
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = %s
                ORDER BY ordinal_position
                """,
                (table,),
            )
            chunks.append(f"CREATE TABLE {table} (")
            rows = cur.fetchall()
            for index, (name, dtype, nullable, default) in enumerate(rows):
                line = f"    {name} {dtype}"
                if default:
                    line += f" DEFAULT {default}"
                if nullable == "NO":
                    line += " NOT NULL"
                if index < len(rows) - 1:
                    line += ","
                chunks.append(line)
            chunks.append(");")
            chunks.append("")

            cur.execute(
                """
                SELECT conname, pg_get_constraintdef(oid)
                FROM pg_constraint
                WHERE conrelid = %s::regclass
                ORDER BY conname
                """,
                (table,),
            )
            for conname, definition in cur.fetchall():
                chunks.append(f"ALTER TABLE {table} ADD CONSTRAINT {conname} {definition};")
            chunks.append("")

            cur.execute(
                """
                SELECT indexname, indexdef FROM pg_indexes
                WHERE schemaname = 'public' AND tablename = %s
                ORDER BY indexname
                """,
                (table,),
            )
            for _, definition in cur.fetchall():
                chunks.append(f"{definition};")
            chunks.append("")
    write("pg-ddl.sql", "\n".join(chunks) + "\n")


def main() -> None:
    collect_tests()
    collect_test_summary()
    collect_version()
    collect_ddl()


if __name__ == "__main__":
    main()
