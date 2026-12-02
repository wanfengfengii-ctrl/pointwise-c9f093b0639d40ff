# 分站领件

`README.md` 说明原有配音业务和普通签件接口。下面是受控签件及换发的新增约定。教室与一个外站分别运行并保管各自的业务库，两站之间只经 HTTP 交件。按批办理，名册在开批时固定，每批最多换发一次，订正版须与原版同课且签发号不同。这里的交付指领取业务已在办理站成立，回包是否送达不影响结果。

## 班务与普通查件

班务仍用 `POST /releases` 签发，可加布尔字段 `controlled`，省略等同于 `false`。受控签发沿用原稿及听证规则，成功给出原签发回执。签发号重投时，稿号与受控意图均须相同，改变任一项返回 409。`GET /staff/releases/{release_id}` 供班务取回固定签发回执及 `controlled`。以往的签件视为普通件。普通 `GET /releases/{release_id}` 对受控签件返回 404，`GET /lessons/{lesson_id}` 的 `handouts` 不列受控签件。原材料、试听和普通签件的读取保持原约定。

签发受控件、查受控档案和下表的班务操作使用请求头 `X-Handout-Staff`，值取两站配置的 `POINTWISE_HANDOUT_STAFF_KEY`。普通领取端不持有此口令，未授权调用班务操作返回 409。领取柜台提交已核对的 `student_id`。装载、切换和核回件由班务原样转递，可暂扣或重投。同课、跨批和过期的件仍须按各自的原办理资格核对。

## 办理入口

编号均为非空字符串，路径中的编号按原接口做百分号编码。请求和回包均为 JSON。

| 操作 | 请求内容 | 返回内容 |
| --- | --- | --- |
| 教室班务 `POST /handout-batches` | `batch_id`、受控原版 `release_id`、`students`、`delegated`。两份名单为无重复的学员号数组，委托名单为总名单的非空子集 | `batch_id`、外站装载件 `load` |
| 外站班务 `POST /handout-batches/{batch_id}/load` | `load` | `batch_id`，表示外站已装妥原版 |
| 教室班务 `POST /handout-batches/{batch_id}/replace` | `replace_id`、受控订正版 `release_id` | `batch_id`、`replace_id`、`state`、外站切换件 `switch`。已受理待核仍返回切换件，原参重投可再取得原件及当前状态 |
| 外站班务 `POST /handout-batches/{batch_id}/switch` | `switch` | `batch_id`、`replace_id`、站端核回件 `confirmation`。原版尚未装妥时返回 202，可待装妥后重投 |
| 教室班务 `POST /handout-batches/{batch_id}/confirm` | `confirmation` | `batch_id`、`replace_id`、`state`。办结时为 `complete` |
| 两站 `POST /handout-pickups` | `batch_id`、`student_id`、`pickup_id` | 首执中的 `batch_id`、`student_id`、`pickup_id`、`site`、`release_id`、`samples`、`source`。`site` 为 `classroom` 或 `branch`，`source` 为原固定签发回执 |
| 教室班务 `GET /handout-batches/{batch_id}` | 无 | `batch_id`、教室当前领取版 `release_id`、全服务余领口径 `policy`、`state` 和 `confirmed` |

开批签出装载件起，受托者在教室等核。外站装妥原版后即使教室停机也可为受托者交付 R1，教室可为未委托者交付 R1。受理换发后，教室立即向从未委托且未领取的学员交付 R2。受托者在教室等核期间申请首领返回 202，原来能在外站办 R1 的人，在外站切换前仍可领取。已领者的首执及复领资格不因换版改变。

全服务公布一种余领口径，`policy` 取 `branch` 或 `classroom`。余领留外站时，切换后外站可在教室停机时首交 R2，教室核回后也不得为受托者首领。余领交回教室时，外站切换后不得再为该批受托者首次交付，教室核回后可在外站停机时为获归还资格者首交 R2。教室查批的 `state` 为 `original`、`pending` 或 `complete`。`confirmed` 按已核明的受托学员编号给出旧版原 `receipt` 或切换当时的 `pickup_site`。余领去向仅表示首领资格，实际领件由首执证明。换发完成时，这两类结果合起来恰好覆盖全体受托者，查询不会办理任何操作。

首次成功的 `pickup_id` 在办理站绑定原批和学员。成功后同站同号同参返回原首执，学员另号首领或成功号改参返回 409。装载、切换、核回的已办原件可重投，迟到旧件不能恢复旧版资格。办理成功返回 200，等核返回 202，字段无效返回 400，未知引用返回 404，越权、串件、资格冲突或改参返回 409。原号等核时可同参续办。

## 工作样例

`handout_lab.py` 的 `prepare_drafts` 在课次 K 建立两份冻结单片稿，旧稿为 `[101]`，订正版为 `[102]`。用 R1、R2 签成受控件，批 P 的学员 A、B、C 中只把 A、B 委托外站。外站装妥后关掉教室，令外站办理 A 的领取号 QA 并扣掉成功回包。教室重开受理换发，暂扣切换件。这时 C 在教室领到 `[102]`，B 在教室等核，A 在外站按 QA 仍领回 `[101]` 的首执。

让外站切换，暂扣核回件。若余领在外站，B 此时已可在外站领 `[102]`。若余领交回教室，B 此时还要等核。教室核得 A 的旧首执和 B 的余领去向后办结，B 可在所公布的站点首领或复领 `[102]`。在另一批等价演练中让 B 在切换前先领旧版，核回应保留 B 的 `[101]`，两站都不得再给 B 首领 `[102]`。重投旧装载件、原领取请求及改参请求可核对各自结果。

## 运行

`.pointwise-runtime.json` 的 `start` 启动环回 API，`/health` 探测就绪。原 `verify` 和 `demo` 分别执行完整旧回归及原工作日。`python3 -B handout_lab.py check` 单独核对夹具使用不同存储、扣一次成功回包以及重开后读回原签件。`station` 可为不同服务入口分别传入 handler 工厂，可用两个独立上下文停开任一站，也可指定要扣回包的方法和路径。交付时保留原回归，并让运行清单的核验与演示实际覆盖分站换发。
