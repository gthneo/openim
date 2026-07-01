# PR-2 · 统一在途管线 + 一个倒数组件(UX 收敛①)

> Open IM/AMR 路线图阶段2。把"发送/草稿/否决"从**四处发送态 + 两套倒数引擎**收敛成
> **一条在途管线 + 一个 `CountdownVeto` 组件**。对应 `openim-inbox-ux-design.md` §7/§8 步1-2。
> 独立 off master(不依赖 PR-1);染色/事为脊在 PR-3。

## 现状:四处发送态 + 两套倒数(源码实证,src/jl/web.py)
1. **composer 倒数条**:`armSend()`(:1182)/`SENDTIMER`(:1191)/`doSend()`(:1198)——按钮 `立即发`/`改改`。
2. **左栏 📤 待发送**:`loadOutbox()`(:1237)——用 `→ chat_id`(裸 id,非人名),`确认发送`/`取消`,重复倒数条的活。
3. **🤖 自动面板三态**:`loadAutocomms()`(:1341);`armAuto()`/`AUTOTIMERS[cid]`(:1369)——**独立第二套倒数**,按钮 `立即发`/`✕否决`;`humanAssist()`(:1361);状态 shadow/arm/human。
4. **digest 闸**"倒数自动发?"项。

→ 两套倒数引擎(`SENDTIMER` vs `AUTOTIMERS`)、两套视觉与按钮,用户要学两套心智。

## 目标:一条在途管线 + 一个组件
- **单一状态机** `inflight`:`suggested → armed(倒数) → sent | failed | canceled`。
- **一个 `<CountdownVeto>` 组件**:`{ target(人名,非 chat_id), body, seconds, onSend, onEdit, onVeto }`——合并 `SENDTIMER`+`AUTOTIMERS` 的全部逻辑,一套按钮(`立即发`/`改`/`✕否决`),切会话即 `cancel()`。
- **autocomms 三态并入同状态机**:`shadow`=suggested(标"观察·不发")、`arm`=armed(倒数)、`human`=suggested(标"交你回")——不再是另开的、按数字 `conversation_id` 的模态。
- **右栏统一"在途"竖列**替掉 composer-bar / 左栏 outbox / autocomms 三处;`outbox` 的 sent/failed 也并入(历史段),且**全程显示人名**(经 `conversations.person_id`/`persons.name`,不漏 chat_id)。

## 落地步骤(本 branch `pr-2-unified-inflight`)
1. 抽 `<CountdownVeto>` 单组件(合并两套倒数;一套按钮;`cancel()` 统一)。
2. 建 `inflightStore`(状态机 + 渲染统一竖列)。
3. `armSend`/`armAuto`/`useDraft` 全部改走 `inflightStore` + `CountdownVeto`。
4. `loadOutbox` 改显示人名并并入在途竖列(pending→armed;sent/failed→历史)。
5. 删除两套重复倒数代码(`SENDTIMER`、`AUTOTIMERS` 旧实现)。
6. (后续 PR-6)整体随前端 SPA 化迁出 `web.py` 内嵌串。

## 验证
- 一处发送入口、一套倒数视觉;切会话取消计时;**人名不漏 chat_id**;sent/failed 可见(不只 pending)。
- `tests/test_web.py`/`test_web_autocomms.py`/`test_web_js_syntax.py` 不回归;新增在途状态机单测。
