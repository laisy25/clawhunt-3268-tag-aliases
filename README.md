# 会员空间平台 · 标签别名与同义词归一（S2-TAX-012）

字典与标签中心的别名管理工单：`PUT /api/taxonomy/tags/{id}/aliases` 覆盖式维护别名，
同一字典内别名不得与其他标签的标准名或别名重复；`normalize(dict, text)` 把搜索词
或 AI 抽取结果映射到标准标签，匹配不上返回空。

技术栈与平台约定一致：Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16（本机实测 16.9）。
58 条 pytest 用例全部跑在真实 PostgreSQL 上（不 mock 数据库、不用 `create_all` 绕过迁移），
另有一份真实 uvicorn + 真实 HTTP 的往返记录。

## 一、实现要点

| 要求 | 落点 |
| --- | --- |
| `PUT .../aliases` 覆盖式更新 | `app/services/aliases.py::set_aliases`：先把该标签旧别名与旧词条整组软删，再按请求顺序重建；传 `[]` 即清空 |
| 每个别名 ≤20 字 | `validate_aliases()` 按 Unicode 码点计数（一个汉字 = 1），超出返回 422 `alias_too_long` |
| 最多 15 个别名 | 同一函数先查数量，超出返回 422 `too_many_aliases`（`TAXONOMY_MAX_ALIASES` 可配） |
| 同字典内别名不得与其他标签名称/别名重复 | 应用层 `_find_conflicts()` 给出可读的 409 明细；数据库层 `taxonomy_term` 的 `uq_term_dictionary_norm` 部分唯一索引（`WHERE deleted_at IS NULL`）兜底，并发下也只会有一份生效 |
| 别名用于搜索 | `GET /api/taxonomy/tags?dictionary_id=&q=` 同时匹配标准名与别名，ILIKE 已转义 `% _ \` |
| 别名用于 AI 抽取结果归一 | `normalize(dictionary, text)` + `POST /api/taxonomy/normalize`：精确优先、其次最长包含匹配，歧义返回空 |
| 归一结果随别名变更即时生效 | 字典 `aliases_version` 作为快照缓存键，写入时 +1，多进程/多实例下一跳即失效，不用重启 |
| 软删除与审计字段 | 四张表统一 `id/org_id/site_id/created_at/created_by/updated_at/updated_by/deleted_at/deleted_by`，别名只软删不物理删 |

## 二、目录结构

```
app/
  config.py              环境变量配置（DSN、别名上限、归一参数、语句/锁超时）
  db.py                  引擎与会话工厂（pool_pre_ping、UTC、statement_timeout）
  textutil.py            折叠函数 fold()：NFKC、去首尾标点、空白压缩、拉丁小写
  models.py              字典、标签、别名、词条索引（含部分唯一索引与检查约束）
  schemas.py             请求/响应模型
  errors.py              统一错误结构 {"error": {code, message, details}}
  seed.py                臆造数据工厂（空间资源 / 政策服务 / 招商线索）
  services/
    tags.py              建字典/建标签、按名或别名搜索、软删标签
    aliases.py           别名校验、冲突检查、覆盖式写入（本单核心）
    normalize.py         normalize / normalize_many / 版本化快照缓存
  api/
    deps.py              租户上下文（X-Org-Id / X-Site-Id / X-Actor）与会话注入
    routes.py            PUT/GET 别名、标签详情、搜索、归一、健康检查
  main.py                应用装配 + 统一异常处理
migrations/versions/3268a1_tag_aliases.py   Alembic 迁移（4 张表、4 个部分唯一索引）
tests/                   58 条用例（真库 + 真迁移 + 真并发）
scripts/
  http_demo.py           真实 HTTP 往返 → evidence/live-run.txt
  collect_evidence.py    pytest 全量输出、PG 版本、真实 DDL → evidence/
  check_github.py        仓库与 PR 匿名可访问性核验 → evidence/github.txt
docs/design.md           一致性方案、锁顺序、归一规则、错误码
evidence/                tests.txt / live-run.txt / pg-version.txt / pg-ddl.sql
```

## 三、运行与测试

```bash
# 1) 依赖
pip install -r requirements-dev.txt

# 2) 准备 PostgreSQL 16（本机实测 16.9），建库并迁移
export TAXONOMY_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/taxonomy
python -m alembic upgrade head

# 3) 起服务
python -m uvicorn app.main:app --host 127.0.0.1 --port 8018

# 4) 跑测试（会话级自动建库 + alembic upgrade head）
export TAXONOMY_TEST_PG_PORT=55832
python -m pytest            # 58 passed

# 5) 重新生成证据
python scripts/collect_evidence.py
python scripts/http_demo.py  # 需要先起 uvicorn:8018
```

测试库由 `tests/conftest.py` 自动 `DROP/CREATE`（默认 `taxonomy3268_test`），
迁移用例另用 `taxonomy3268_mig`；每个用例前 `TRUNCATE` 四张业务表，互不污染。
`TAXONOMY_TEST_PG_HOST/PORT/USER` 三个环境变量可指向任意 PG 16 实例。

## 四、接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| PUT | `/api/taxonomy/tags/{tag_id}/aliases` | 请求体 `{"aliases": ["场地出租", "会议室租赁"]}`；覆盖式；200 返回 `aliases / alias_count / aliases_version` |
| GET | `/api/taxonomy/tags/{tag_id}/aliases` | 读当前别名（按提交顺序） |
| GET | `/api/taxonomy/tags/{tag_id}` | 标签详情（名称、状态、别名） |
| GET | `/api/taxonomy/tags?dictionary_id=&q=` | 按标准名或别名搜索，ILIKE 已转义 |
| POST | `/api/taxonomy/normalize` | 请求体 `{"dictionary_id": "...", "text": "场地出租"}`；响应 `{matched, tag, input_text}` |
| POST | `/api/taxonomy/tags` `/dictionaries` | 建标签/建字典（联调与测试用的最小底座） |
| GET | `/healthz` | 健康检查（真跑一次 `SELECT 1`） |

租户与操作人来自网关注入的请求头 `X-Org-Id` / `X-Site-Id` / `X-Actor`，缺省取部署配置；
跨租户访问一律 404，不泄露「存在但无权」的信息。

## 五、`normalize` 语义

```python
from app.services.normalize import normalize

hit = normalize(dictionary_id, "客户想找 会议室租赁 两周", session=db)
hit.name          # "场地租赁"
hit.match_kind    # "alias"（精确命中别名）/ "name"（精确命中标准名）/ "substring"（短语内包含）

# 离线批处理：自带词条，不碰数据库与缓存
normalize(dictionary_id, "场地出租", terms=term_rows)
```

- 签名是 `normalize(dict, text)`；`session` 与 `terms` 都是可选关键字参数（二选一），
  在线请求走 `session`（带版本化快照缓存），离线批处理走 `terms`（纯函数）。

- 折叠：NFKC → 去首尾空白与标点 → 内部空白压缩 → 拉丁小写；中文不做繁简或拼音转换。
- 匹配：先精确，再短语内包含；同一层取最长词；长度相同且指向不同标签时判为歧义返回 `None`，
  不让 AI 抽取结果被随机归一。
- ASCII 词要求词边界（`car` 不会在 `carpet` 里命中），中文按子串匹配。
- 返回 `None` 表示「没匹配上」，调用方应保留原文而不是硬塞一个标签。

## 六、错误码

| HTTP | code | 触发条件 |
| --- | --- | --- |
| 404 | `tag_not_found` / `dictionary_not_found` | 标签或字典不存在、已软删、或不属于当前租户 |
| 409 | `alias_conflict` | 别名撞同字典内其他标签的标准名（`conflict_kind=name`）或别名（`alias`），`details.conflicts` 列出全部冲突项 |
| 409 | `tag_name_conflict` | 新建标签时名称已被占用 |
| 422 | `too_many_aliases` | 一次提交超过 15 个别名 |
| 422 | `alias_too_long` | 单个别名超过 20 字 |
| 422 | `empty_alias` | 别名去空白后为空 |
| 422 | `duplicate_alias_in_payload` | 同一请求内两个别名折叠后相同（如全角 `ＩＢＭ` 与半角 `IBM`） |
| 422 | `validation_error` | 结构不合法（非字符串、未知字段等） |

## 七、范围与边界

本单只做「别名 + 归一 + 搜索联动」，明确不含：别名审计历史页、批量导入、拼音/繁简自动同义、
pg_trgm 模糊相似度、前端页面。标签本身的完整 CRUD（改状态、合并）属于其它工单，
本单只保留建标签/建字典的最小底座，并已通过 `taxonomy_term` 与将来合并工单的
`merged_into_id` 语义兼容（合并时把源标签词条整体改挂到目标标签即可）。

## 八、证据

| 文件 | 内容 |
| --- | --- |
| `evidence/tests.txt` | `python -m pytest` 全量输出，末行 `58 passed` |
| `evidence/tests-summary.txt` | `pytest --collect-only -q` 的 58 条用例完整清单与按文件条数 |
| `evidence/live-run.txt` | 真实 uvicorn:8018 上的 18 步 HTTP 往返（含 409 / 422 / 200） |
| `evidence/pg-version.txt` | 本机 PostgreSQL 16.9、编码、locale（C，故未用 pg_trgm） |
| `evidence/pg-ddl.sql` | 四张表的列、约束、索引（从真实库读出） |
| `evidence/github.txt` | 仓库与 PR 地址、diff 统计、匿名免 token 可访问性核验结果 |

## 九、仓库与 PR

- 仓库（public）：<https://github.com/laisy25/clawhunt-3268-tag-aliases>
- PR：<https://github.com/laisy25/clawhunt-3268-tag-aliases/pull/1>（`main ← feat/3268-tag-aliases`，36 个文件 / +4713 行）
