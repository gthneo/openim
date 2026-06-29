# PR-1 · 规范态 schema + 版本化 migrations + matter 事件溯源 + doctor

> Open IM/AMR 路线图阶段1。把 schema 从"单文件 `executescript` + 散装 ALTER"升级成
> **规范态(schema.sql) + 版本化迁移(migrations.py) + matter 事件溯源(matter_events.py) + `jl doctor --fix`**。
> 这是整条 PR 依赖链的根(PR-2/3/4 都 blockedBy 它)。

## 为什么
- 现状:`db.init_db` = `executescript(schema.sql)`(全 `IF NOT EXISTS`)+ `_ensure_columns`(散装幂等 ALTER)。**没有 `PRAGMA user_version`,做不了"改形/回填"类迁移。**
- `matters.status`/`diagnosis` 是**就地 UPDATE**,无历史、不可回滚、不可重算——违背白皮书"matter=事件日志+投影态(日志不可变、状态可重算)"。

## 改了什么(本 PR 的真实 diff)
1. **`src/jl/migrations.py`(新)** — `PRAGMA user_version` + 有序、幂等的迁移表 + `run_migrations()` + `doctor(fix=)`。
   - 迁移1 `matter_events`:建表 + 从现有 matters 回填一条 `created` 事件。
   - 迁移2 `outbox_idempotency`:加 `idempotency_key` + 非空唯一索引(防双确认双发)。
2. **`src/jl/matter_events.py`(新)** — `append_matter_event` / `replay_matter`(fold→投影) / `rebuild_matter_projection`(状态可重算自愈) / `rebuild_all_matter_projections`。
3. **`src/jl/schema.sql`** — 加 `matter_events`(规范态,fresh DB 直接有)+ outbox `idempotency_key`/唯一索引 + outbox status 注明 `pending|sent|failed|canceled`。
4. **`src/jl/db.py`** — `init_db` 末尾调 `migrations.run_migrations(conn)`(幂等:fresh DB 已是规范态,仅 stamp)。

## 还需接的线(本 PR 的评审面 / 收尾)
把 db.py 的 6 个 matter 写入函数改成**双写**(原投影 UPDATE/INSERT + `append_matter_event` 同事务),事件为真相、matters 行为投影:
- `create_matter`(db.py:818) → `append_matter_event(conn, mid, "created", detail={"status":status,"diagnosis":...})`
- `set_matter_status`(:877) → `"status_changed"` `{status}`
- `set_matter_diagnosis`(:883) → `"diagnosis_set"` `{diagnosis}`
- `link_matter_person`(:835) → `"person_linked"` `{person_id}`
- `link_matter_conversation`(:841) → `"conversation_linked"` `{conversation_id}`
- `add_commitment`(:889)/`set_commitment_status`(:902) → `"commitment_added"`/`"commitment_resolved"` `{commitment_id,...}`
- 并加 `jl doctor [--fix]` CLI(`cli.py`)→ 调 `migrations.doctor(conn, fix=...)`。

## 不在本 PR(后续)
- `persons_overview`/`get_conversations` 带 days+color → **PR-3**(染色)。
- 统一在途管线/一个倒数 → **PR-2**。

## 验证
- 新建 DB:`init_db` 后 `PRAGMA user_version` = 2;`matter_events`、`outbox.idempotency_key` 存在。
- 旧 DB 模拟(删 `matter_events`、`user_version=0`):`run_migrations` 后回到 2、`matter_events` 建好且回填。
- `jl doctor` 报告 pending;`jl doctor --fix` 跑迁移 + 重建投影。
- 现有测试 `tests/test_db.py`/`test_migrate.py` 不回归;新增 `test_matter_events.py`(append→replay→rebuild 等价)、`test_migrations.py`(fresh + 旧 DB 两路径)。
