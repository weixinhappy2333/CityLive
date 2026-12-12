# CityLive v0.5.0 免复制到店核销验收

验收日期：2026-12-08。项目：`D:\codex\2026-12-02\li\outputs\citylive`。
全部门店与免费券为自编演示数据。使用本机真实 MySQL InnoDB、Redis、FastAPI、Vue 和 Microsoft Edge；没有接口替身。

## 页面操作

服务已按当前代码启动，网页 `http://127.0.0.1:15173/`，API 文档 `http://127.0.0.1:18012/docs`。

1. 顾客登录，领券后打开“我的券包”，在使用期内的待使用订单点击“申请核销”。页面显示“等待商家确认”。
2. 另一个浏览器会话登录该门店商家，打开“商家后台”。顶部“待核销”每 5 秒读取本店申请，显示订单、券、顾客账号编号和申请时间。
3. 到店核对顾客账号和订单后，店员在对应行点“确认核销”。待办消失，本店记录更新，顾客券包自动显示已核销、时间和操作人。

两端均有手动刷新入口；切走商家后台时清理定时器，顾客只在券包标签轮询。自动刷新失败显示可读错误，下次轮询继续。网络正常且页面活跃时通常为下一轮 5 秒轮询加请求耗时；后台标签可能被浏览器降频。备用凭证核销入口继续保留。

## 本轮真实结果

主库新建免费券 **#295**，发放量 1；网页注册顾客 **#45**，领取新订单 **#39**；商家操作人 **#42**，绑定门店 **12**。

| 时刻 | 库存 | 此券订单数 | 订单状态 | 申请时间 UTC | 核销信息 |
|---|---:|---:|---|---|---|
| 发布后、领取前 | 1 | 0 | — | — | — |
| 网页领取后 | 0 | 1 | claimed | null | null |
| 顾客申请后 | 0 | 1 | claimed，pending=true | 2026-12-08 02:59:37 | null |
| 商家确认后 | 0 | 1 | redeemed，pending=false | 保持首次申请时间 | redeemed_at / redeemed_by 已记录 |
| 重复确认后 | 0 | 1 | redeemed | 不变 | 核销时间和操作人不变 |

精确时间、全部 HTTP 响应、request ID、数据库前后数据见 [browser-http-mysql.json](../evidence/redemption-request/browser-http-mysql.json)。顾客点击申请后，商家不点击刷新或导航，待办自动出现；商家确认后，顾客不点击刷新，自动看到已核销。新订单通知由原有 worker 真实创建且仅 1 条。

| 用例 | 实际结果 |
|---|---|
| 顾客申请 / 重复申请 | 200 / 200，首次申请时间不变，本店列表仅一条 |
| 另一普通账号代申请 | 404，与不存在的本人订单统一 |
| 普通账号冒充店员确认 | 403 |
| 门店 18 的商家确认门店 12 订单 | 403，且门店 18 待办不包含该单 |
| 店员网页确认 | 200，记录核销时间和当前商家用户 ID |
| 重复确认 / 核销后再次申请 | 409 / 409，订单核销信息不变 |
| 两个独立 MySQL 连接同时申请 | 200 / 200，同一申请时间，无重复待办 |
| 两个独立 MySQL 连接同时确认 | 200 / 409，只完成一次 |
| 凭证入口与新确认入口同时核销 | 200 / 409，复用同一订单锁 |
| 过期、未到使用期、券与订单门店不一致 | 409，不写申请时间 |
| 申请后到期 | 从待办过滤，顾客显示已过期；确认409 |
| 下架后已领券使用 | 申请与确认仍成功 |
| 没有申请直接确认 | 409；原有凭证入口仍可核销 |

**58 项 pytest 全通过，0 失败、0 跳过，耗时 47.57 秒。** 新增核销申请相关 8 项，JUnit：`evidence/redemption-request/pytest.xml`；首次聚焦运行 8 项耗时 10.60 秒。测试实际连接专用 `cityhub_test` MySQL 和真实 Redis，主库不会被测试重建。有 1 条第三方 TestClient 弃用警告；依赖升级未纳入本次改动。

原有商家全流程脚本也重新通过：网页管理员开通商家、网页发券发布、两个新用户争抢最后一张（201/409）、下架、凭证核销、券包/通知、退出；独立 HTTP 请求抢券与核销竞争也通过。证据 `evidence/merchant-lifecycle.json`。库存扣减后建单失败回滚、重复领取返回原单、缓存回源和队列重复投递等均在本轮 58 项全量测试中回归。

前端生产构建通过；Alembic 检查通过（No new upgrade operations detected）；真实浏览器无 pageerror，测试密码和会话 token 没有出现在应用日志。

## 数据迁移与实现约定

迁移 `cf721a091203` → `d81208091001`：只为 `orders` 增加可空 `redemption_requested_at` 和索引 `ix_orders_shop_redemption(shop_id,status,redemption_requested_at)`。原订单仍是唯一记录，申请只填一次时间，因此不存在重复待办行。已核销后保留申请时间用于审计。

主库迁移前后 **35 笔订单、45 张券、35 条通知、35 个通知事件**数量与原字段 SHA256 摘要完全一致。见 `migration-before.json`、`migration-after.json`；比较时排除新增可空字段，另核对所有旧行该字段为 null。没有重建表、回填库存或重置订单。迁移后才新建本轮测试业务记录。

顾客申请必须本人过滤后 `SELECT ... FOR UPDATE`；商家确认重新锁订单并 `populate_existing`，使用服务端登录身份校验门店，不能依赖页面传来的门店号或顾客 ID。确认先校验申请存在，再由公共核销函数检查当前状态、当前时间和适用门店，成功时同事务更新状态、时间、操作人。凭证旧入口也复用此公共函数。`redemption_pending` 是派生显示标记，申请期间底层状态仍为 claimed；库存和通知不因申请/核销二次变化。

申请待办直接读取持久化 MySQL 订单，不依赖 Redis 或后台消息投递。Redis 继续用于缓存、领取限流和原异步领取通知。

## 教学入口

| 内容 | 文件与函数 | 行号 |
|---|---|---:|
| 顾客点击申请及券包刷新 | `frontend/src/App.vue`：requestRedemption / loadOrders | 41 / 27 |
| 顾客按钮、等待状态和已核销信息 | `frontend/src/App.vue`：券包模板 | 99 |
| 本人过滤、锁定和首次申请时间 | `app/commerce.py`：request_redemption | 182 |
| 本店待办过滤和分页 | `app/commerce.py`：pending_redemptions | 197 |
| 商家刷新与确认操作 | `frontend/src/Workspaces.vue`：loadPending / confirmPending | 14 / 23 |
| 商家待核销列表与分页按钮 | `frontend/src/Workspaces.vue`：pending-redemptions | 74 |
| 确认时锁订单、验证门店与申请 | `app/commerce.py`：confirm_redemption_request | 208 |
| 新旧入口共享核销检查与提交 | `app/commerce.py`：check_redeemable / complete_redemption | 147 / 163 |
| 持久申请字段 / 待办索引 | `app/models.py`：Order | 73 / 77 |
| 并发确认、新旧入口竞争 | `tests/test_redemption_requests.py` | 98 / 112 |
| 可重复的真实网页演示 | `scripts/redemption_request_acceptance.py`：main | 22 |

## 实际执行与复跑

本轮依次实际执行：主库迁移前摘要 → `alembic upgrade head` → 迁移后摘要逐表核对；重启应用；全量 pytest、前端生产构建、新旧网页验收、Alembic 检查。以下命令均从项目根目录执行；聚焦与全量测试在独立测试库运行，新网页脚本每次新建演示账号、券和订单。

```powershell
Set-Location D:\codex\2026-12-02\li\outputs\citylive
.\runtime\clean-venv\Scripts\python.exe -m alembic upgrade head
.\scripts\stop-local.ps1 -AppOnly
.\scripts\start-local.ps1
.\runtime\clean-venv\Scripts\python.exe -m pytest tests/test_redemption_requests.py -q --junitxml=evidence/redemption-request/pytest-focused.xml
.\runtime\clean-venv\Scripts\python.exe -m pytest -q --junitxml=evidence/redemption-request/pytest.xml
.\runtime\clean-venv\Scripts\python.exe -m scripts.redemption_request_acceptance
.\runtime\clean-venv\Scripts\python.exe -m scripts.merchant_acceptance
.\runtime\clean-venv\Scripts\python.exe -m alembic check
Push-Location frontend
npm.cmd run build
Pop-Location
```

演示账号凭据仅写入被 Git 忽略的 `runtime/private/latest-redemption-access.json`，供本机复看 #39。重新运行会更新账号文件和验收 JSON 中的编号；README 中 #39 指本次最终验收。所有截图/公开证据不含密码或会话 token。

截图：

- [顾客等待商家确认](../evidence/redemption-request/customer-waiting.png)
- [商家自动出现待办](../evidence/redemption-request/merchant-pending.png)
- [商家确认完成](../evidence/redemption-request/merchant-confirmed.png)
- [顾客自动看到已核销](../evidence/redemption-request/customer-redeemed.png)

本轮未验证：Docker 构建/启动、外部 HTTPS、新版独立空环境全流程、真实 Redis 进程停机恢复脚本。旧版相应验证边界见历史报告；本轮真实 Redis 单元/集成测试和普通通知送达通过，不把旧版进程停机证据冒充本轮重新执行。上述待验项不影响本机已实测的新增核销闭环。
