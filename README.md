# comm-rules — 提成规则行模型与条件参数校验

一个提成规则版本（`comm_rule_version`，本单不实现版本表本体）下的**规则行** `comm_rule_item`：
表结构与 Alembic 迁移、JSON Schema（draft 2020-12）、写入前的两层校验、可机器断言的错误码与字段路径、
10 组合法 / 10 组非法样例的参数化测试，以及 PostgreSQL 16 上的集成测试。

* 运行时：Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16 / jsonschema 4.x
* 金额一律整数分（`*_cents`），比例一律基点（`*_bp`，10000 bp = 100%）
* 表遵循统一约定：`id(uuid)`、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`（软删除）
* 连接串只从环境变量 `COMM_RULES_PG_URL` 读取，仓库里没有任何默认地址或口令

## 1. 目录

```
src/comm_rules/
  schemas/comm_rule_item.schema.json   # draft 2020-12 schema（本单的规范件）
  validators.py                        # 两层校验：schema 层 + 业务规则层
  errors.py                            # Issue / ValidationOutcome / RuleItemInvalid
  models.py                            # SQLAlchemy 2.0 模型（含表级 CHECK 与部分唯一索引）
  service.py                           # 写入路径：先校验后落库，唯一冲突翻译回同样的错误码
  api.py                               # FastAPI：/validate 干跑 + POST 写入
  db.py                                # engine / session，URL 只从环境变量来
migrations/
  versions/0001_comm_rule_item.py      # 建表 + CHECK + 部分唯一索引 + 数组顺序触发器
tests/
  samples/valid/*.json                 # 10 组合法样例
  samples/invalid/*.json               # 10 组非法样例（每组一个明确缺陷）
  samples/manifest.json                # 每个样例的期望错误码与期望字段路径
  test_samples.py                      # AC-3
  test_tiers.py                        # AC-1
  test_split.py                        # AC-2
  test_schema.py                       # schema 单字段规则与边界
  test_version_rules.py                # 版本内唯一性与条件重叠
  test_pg_integration.py               # PostgreSQL 16 真库：迁移、CHECK、唯一索引、软删除
scripts/
  validate_sample.py                   # 单文件校验 CLI（0 合法 / 1 拒绝 / 2 用法错）
  write_ac_log.py                      # 生成 docs/checks/ac-states.log
docs/checks/ac-states.log              # 每条判据的 期望 / 实测 / 证据文件
evidence/                              # 两次真实运行的 pytest 日志
```

## 2. 运行

```bash
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 不需要数据库的 133 条用例（15 条 PG 集成用例自动跳过）
python -m pytest -q

# 全部 148 条，需要一台 PostgreSQL 16
export COMM_RULES_PG_URL='postgresql+psycopg://<user>:<password>@<host>:<port>/<db>'
python -m pytest -q
```

`tests/conftest.py` 的 `pg_version` fixture 为每个用例建一个临时 schema、用 Alembic 迁到 `head`、跑完 `DROP SCHEMA ... CASCADE`，
所以集成测试不会污染库里的既有对象，也可以和别的工程共用一个库。

## 3. 迁移

```bash
export COMM_RULES_PG_URL='postgresql+psycopg://<user>:<password>@<host>:<port>/<db>'
alembic upgrade head        # 建 comm_rule_item
alembic downgrade base      # 删表与触发器函数
```

`alembic.ini` 里的 `sqlalchemy.url` 故意留空，`migrations/env.py` 只读 `COMM_RULES_PG_URL`，避免把连接串写进仓库。
迁移不依赖任何扩展（不需要 `pgcrypto`/`pgvector`），主键默认值用服务端 `gen_random_uuid()`（PG 13+ 内置）。

## 4. 字段说明

### 4.1 表 `comm_rule_item`

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | uuid | PK，默认 `gen_random_uuid()` | |
| `org_id` / `site_id` | uuid | NOT NULL | 统一租户/站点维度 |
| `version_id` | uuid | NOT NULL，复合索引 | 所属规则版本；本单不建版本表，按外部键处理 |
| `item_code` | varchar(8) | NOT NULL，`(version_id, item_code)` 部分唯一 | 版本内唯一，形如 `R01` |
| `priority` | integer | NOT NULL，1–9999，`(version_id, priority)` 部分唯一 | 越小越先匹配 |
| `name` | varchar(120) | NOT NULL | 展示名，schema 层限 30 字 |
| `conditions` | jsonb | NOT NULL，`jsonb_typeof = 'object'` | 匹配条件，见 4.2 |
| `calc` | jsonb | NOT NULL，`jsonb_typeof = 'object'` | 计提参数，见 4.3 |
| `created_at` / `updated_at` | timestamptz | NOT NULL，默认 `now()` | |
| `created_by` | uuid | 可空 | |
| `deleted_at` | timestamptz | 可空 | 软删除；两个唯一索引都带 `WHERE deleted_at IS NULL` |

`name` 在库里给 120 是为了容纳 30 个汉字或更长的历史数据留白，真正的 30 字上限在 schema 层（`maxLength: 30`）与校验层执行。

### 4.2 `conditions`

| 字段 | 取值 | 规则 |
| --- | --- | --- |
| `deal_types` | `new` / `renewal` / `upgrade` | 多选，1–3 项，去重 |
| `membership_levels` | 会员等级字典值 | 多选，**空数组表示不限** |
| `space_types` | `none` / `flex_desk` / `fixed_desk` / `private_office` | 多选，1–4 项，去重 |
| `lease_months_min` / `lease_months_max` | 1–60 | 含端点，`min <= max` |
| `lead_sources` | `self` / `public_pool` / `referral` / `channel` / `event` / `academy` | 多选，1–6 项，去重 |

`conditions` 只允许这 6 个键。押金、代收水电费固定不计提，所以**不允许**出现
`deposit` / `utility_fee` / `excluded_fees`——三者都会以 `unknown_field` 被拒，数据库侧还有同名 CHECK 兜底。

### 4.3 `calc`

| 字段 | 规则 |
| --- | --- |
| `tiers` | 超额累进，1–12 档；每档 `from_cents`（整数，≥0）与 `rate_bp`（0–3000）；**第一档 `from_cents` 必须为 0**；`from_cents` **严格递增** |
| `discount_factors` | 0–20 项；每项 `max_discount_bp` 与 `factor_bp`（均 0–10000）；`max_discount_bp` **严格递增**，桶不重叠 |
| `contract_cap_cents` | 单合同累计提成上限，整数分或 `null`（不封顶）；给值时必须 ≥1 |
| `split` | `owner_bp` + `assist_bp` **必须恰好等于 10000**，两项各自 0–10000 |

`tiers` 与 `discount_factors` 的顺序本身就是语义：档位按 `from_cents` 从小到大、折扣桶按 `max_discount_bp` 从小到大，
所以校验同时拒绝「乱序」和「重复」，不额外要求调用方排序后再提交。

## 5. 两层校验

`validate_rule_item(payload, existing=None, ignore_index=None) -> ValidationOutcome`，一次返回**全部**问题，不是一个一个抛。

| 层 | `layer` | 覆盖 | 典型 `code` |
| --- | --- | --- | --- |
| JSON Schema | `schema` | 类型、枚举、数值区间、数组长度、去重、未知字段、必填 | `required_missing`、`type_invalid`、`enum_invalid`、`range_invalid`、`length_invalid`、`duplicate_items`、`unknown_field`、`pattern_invalid` |
| 业务规则 | `rule` | 跨字段/跨位置：首档归零、档位递增、折扣桶递增、分成合计、租期不倒挂、版本内唯一、条件重叠 | `tier_first_from_cents_zero`、`tier_from_cents_not_ascending`、`discount_threshold_not_ascending`、`split_sum_invalid`、`lease_range_inverted`、`rule_never_matches`、`item_code_duplicate`、`priority_duplicate`、`condition_overlap` |

为什么必须分两层：`split` 两项之和、`tiers` 首档为 0 这类约束跨字段或多个数组元素，JSON Schema 单节点关键字表达不了；
反过来枚举、区间这些写在 schema 里可以让非 Python 调用方（前端、H5、其他语言服务）直接复用同一份规范件。

`path` 是 RFC 6901 JSON Pointer，空串表示文档根；`severity` 只有 `error` 会让 `valid=false`，`warning` 会随结果一起返回但不拦写入
（目前只有两类 warning：`condition_overlap` 条件重叠、`tier_rate_decreasing` 档位费率不升）。

### 5.1 写入路径

`service.create_rule_item(session, org_id, site_id, version_id, payload)`：

1. 读出同版本未删除的行，作为 `existing` 传入校验（唯一性 + 重叠提示）；
2. 有任何 `error` 就抛 `RuleItemInvalid(outcome)`，**一行都不写**；
3. 通过后插入；若仍触发唯一索引（并发下的竞态），`IntegrityError` 被翻译回 `item_code_duplicate` / `priority_duplicate`，调用方看到的错误码一致。

`update_rule_item` 用 `ignore_index` 把自己从 `existing` 里排除，所以「原样保存」不会被判成与自己冲突。

### 5.2 HTTP 面

```
POST /api/v1/comm-rule-items/validate   干跑，永远 200，body 是 {valid, issues[]}
POST /api/v1/comm-rule-items?version_id=&org_id=&site_id=   写入，成功 201，被拒 422 + issues[]
GET  /healthz
```

## 6. 验收对照

| AC | 判据 | 用例 |
| --- | --- | --- |
| 1 | `tiers` 首档 `from_cents != 0` 或档位非严格递增时校验失败，并返回字段路径 | `tests/test_tiers.py`（19 条）；路径为 `/calc/tiers/0/from_cents`、`/calc/tiers/<i>/from_cents` |
| 2 | `split` 两项之和 ≠ 10000 时校验失败 | `tests/test_split.py`（18 条）；路径 `/calc/split` |
| 3 | 10 合法 + 10 非法样例结果与预期一致 | `tests/test_samples.py`（参数化 20 组 + 5 条清单自检） |

每条判据的期望值、实测值和证据文件在 `docs/checks/ac-states.log`（TSV，字段：AC / check / expected / actual / evidence）。

## 7. 真实运行结果

| 场景 | 命令 | 结果 | 日志 |
| --- | --- | --- | --- |
| 无数据库 | `python -m pytest -q` | 133 passed, 15 skipped | `evidence/pytest-no-pg.log` |
| PostgreSQL 16 | `COMM_RULES_PG_URL=... python -m pytest -q` | 148 passed | `evidence/pytest-pg16.log` |

PG 集成用例实测确认：迁移建表后列顺序与类型符合预期、8 个 CHECK 与 1 个触发器在位、两个部分唯一索引的 `indexdef` 含 `deleted_at IS NULL`；
绕过服务层直接 SQL 插入非法数据会被数据库拒绝（错误信息里带约束名），软删除后同一 `item_code` + `priority` 可以重新插入。

## 8. 已知限制

* 本单只做规则行，**不做版本表**（`version_id` 是外部键），也不做规则匹配引擎与提成计算——那属于同模块的后续工单。
* `membership_levels` 是字典值，本仓库用 4 个占位枚举（`basic` / `standard` / `premium` / `flagship`）演示形状；接入时把 `schemas/comm_rule_item.schema.json` 里该枚举换成字典表导出的值即可，校验层不需要改。
* 条件重叠（`condition_overlap`）只做**提示**不做拦截：业务上允许两条规则条件相交、由 `priority` 决定谁先命中，硬拦会把合法配置判死。
* 档位费率递减（`tier_rate_decreasing`）同样是 warning：累进表的常见形态是递增，但并不排除有意设计的分段下调。
* 表级约束与 Python 校验是两套实现，新增规则时要同时改 `validators.py`、`models.py` 与迁移，否则两边会漂移；`tests/test_pg_integration.py` 用「绕过服务层直接 SQL」的用例盯着这条缝。
* `name` 的 30 字上限只在应用层执行（库里留 120），直接 SQL 写入可以超长；这是为了让历史数据导入不被卡住，若要求库级强约束，把列改成 `varchar(30)` 即可。

## 9. 对接点

* 规则版本表（`comm_rule_version` 及其状态机）——本单以 `version_id` 外部键占位。
* 会员等级字典——`conditions.membership_levels` 的取值来源。
* 提成计算服务——读取 `tiers` / `discount_factors` / `contract_cap_cents` / `split` 做超额累进计提；本单只保证这些参数合法且字段路径可定位。

