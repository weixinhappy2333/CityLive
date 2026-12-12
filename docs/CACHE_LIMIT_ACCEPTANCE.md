# CityLive v0.4.0 缓存恢复与领券限流验收（2026-12-03）

项目绝对路径：`D:\codex\2026-12-02\li\outputs\citylive`。全部门店资料与免费券均为自编演示数据，无支付、无真实商家接入。本报告区分真实依赖、显式故障注入和历史结果。

## 运行与网页入口

- 网页：http://127.0.0.1:15173/；API 文档：http://127.0.0.1:18012/docs。
- 商家登录 → 商家后台 → 修改“营业时间” → 保存门店资料；下方“门店缓存刷新 → 刷新缓存任务”查看 pending/completed、次数、最后错误及完成时间。仅能看到本店任务。
- 用户登录 → 发现好店 → 12 号店 → 立即领取。超过账号额度时显示429及等待秒数；我的券包仍能查询已有订单。
- 演示账号查看本机忽略文件 `DEMO_ACCESS.md`；新建商家与用户使用网页注册/管理后台。不要在公开报告写密码、令牌或核销凭证。

```powershell
Set-Location D:\codex\2026-12-02\li\outputs\citylive
.\scripts\stop-local.ps1 -AppOnly
.\scripts\start-local.ps1
# 启动脚本会执行增量迁移；MySQL/Redis 数据卷不重置。
```

## 可复跑命令与输出

```powershell
# 全套：50项测试、下述故障验收、原HTTP/网页及商家全流程、证据导出
.\scripts\test.ps1 *>&1 | Tee-Object evidence\cache-limit\full-regression.txt

# 单独复现“只拒绝第一次DEL”，并重启独立验收worker
.\scripts\verify-cache-limits.ps1

# 停止/恢复本项目真实Redis进程，验证实际连接失败降级与通知补发
$env:PYTHONIOENCODING='utf-8'
.\runtime\clean-venv\Scripts\python.exe -m scripts.redis_process_acceptance

# 数据库模型/依赖/前端检查
.\runtime\clean-venv\Scripts\python.exe -m alembic check
.\runtime\clean-venv\Scripts\python.exe -m pip check
Push-Location frontend
npm.cmd run build
Pop-Location
```

单测只重建专用 `cityhub_test`，有库名保护；HTTP/网页验收向本机演示主库追加带批次号的免费券与账号，不清空已有订单、库存、通知。首次 DELETE 故障脚本要求演示 admin/12/18 已初始化；正式无种子环境须先按 README 显式创建管理员与门店。`verify-cache-limits.ps1` 暂停正常 worker，避免抢走验收任务，结束后恢复正常启动；验收API/Vite/worker使用临时端口及同一真实MySQL/Redis，进程树在finally里关闭。故障代理只存在于脚本，不是业务API的隐藏故障开关。

## 已通过的结果与前后证据

| 验收 | 实际结果 | 可复跑证据 |
|---|---|---|
| 增量升级兼容 | `bd712f890120 → cf721a091203`；原12订单、19券、12通知、12通知事件行数及完整行摘要一致 | `migration-before.json` / `migration-after.json`；unchanged=true |
| 真实测试 | 50 passed，0失败/跳过；1条第三方TestClient弃用警告 | `evidence/pytest.xml`、`full-regression.txt`；历史40项记录在baseline目录 |
| 第一次DELETE失败 | 先GET并缓存09:00–21:00；网页保存22点；真实MySQL已22点，Redis保留21点，HTTP仍hit21点；task pending/attempts=1 | `acceptance.json → checks.first_delete_failure`；`cache-pending.png` |
| 后台提前恢复 | 同一现有worker模块扫描MySQL任务，第二次DELETE成功；小于旧键剩余约60秒TTL；下一GET为miss且22点 | `checks.background_recovery`记录实测秒数/PTTL；`cache-completed.png` |
| 进程重启 | 第一worker进程树终止；pending行仍在MySQL；新进程尝试次数1→2、completed并清旧键 | `checks.process_restart`含不同PID及前后状态 |
| 幂等与回填竞态 | 完成任务重复执行不增加次数；两个连接处理同一待删任务只增加一次；缺失键DELETE成功；共享锁阻止旧查询晚回填 | `tests/test_cache_limits.py` 的重复任务、延迟回填用例；JUnit |
| 更新任务同事务 | 制造门店唯一约束冲突409，营业时间与任务数量一起回滚 | `test_shop_and_task_rollback_together` |
| 同账号/另一账号/窗口 | 隔离验收配置4秒2次；201/404后第三次429，Retry-After；另一账号201；等4.2秒后新领201 | `checks.rate_limit`、`checks.window_recovery` |
| 429无业务副作用 | 被限流券库存仍1、订单0，通知0；真实Vue点击显示“秒后重试” | `checks.web_rate_hint`真实前后快照；`claim-429.png` |
| 原单重放 | 额度已满仍200且返回第一次订单编号，库存不再扣减 | `checks.rate_limit.original_order_replay`及单测 |
| Redis故障降级 | TCP代理阻断Redis命令时领券201、订单可查询，通知后补发；另执行真实Redis服务器停止/恢复验收 | `checks.redis_transport_outage`；`redis-process-recovery.json`记录实际ConnectionError或TimeoutError |
| 事务回滚 | 库存UPDATE之后注入Python异常；库存1→1、订单0→0，通知0 | `checks.transaction_rollback`；原事务测试 |
| 发券到核销 | 管理员开商家、网页保存草稿发布1张免费券、两个新注册用户抢最后一张201/409、本人券包、商家核销、用户看到已核销 | `evidence/merchant-lifecycle.json`与lifecycle截图；该流程使用正常主API及默认限流 |
| 并发回归 | 两条独立TCP请求抢最后一张只一单；同单并发核销200/409；重复领取原单；下架后原券可用 | `merchant-lifecycle.json → tcp_concurrency`、`evidence/concurrency.json`及JUnit |
| 工程检查 | Vite生产构建成功，pip无坏依赖，Alembic模型无待生成变更 | `engineering-checks.txt` |

上表中短文件名均位于 `evidence/cache-limit/`；明确写 `evidence/...` 的为原有回归输出。`acceptance.json`记录的是实际快照，不是手写预期。单测里的异常替身、真实TCP代理、真实Redis进程停止分别标注，未把故障注入描述为外部服务自然事故。

本次实际记录：旧键剩余59.997秒TTL，首次删除失败后4.532秒由后台清除。真实Redis进程停止时本机抛出 `TimeoutError`，新领201、原单重放200；MySQL库存0、订单1、通知0，事件queued并记录发布失败。Redis恢复后该事件第三次发布成功、completed、通知1；重复投递后通知仍1。关联日志见 `correlated-events.jsonl`，命令索引见 `commands.json`。

## 对参考提交的取舍

实际读取了 CityHub `02b45fe54c7c01ca380715e14f1dadb6c5b46c72` 的 `ShopServiceImpl.update`、`CacheDeleteListener`、`VoucherOrderController`、`RateLimitAspect` 与 `sliding_window.lua`。下载来源及 SHA-256 摘要见 [source.json](../evidence/cache-limit/reference/source.json)。

参考实现更新门店后尝试删Redis，抛错时向RocketMQ发送删除消息；监听器失败会抛错以便重投。CityLive沿用“提交业务后尝试删除、失败后台恢复”的目标，使用同事务MySQL待删记录与现有Python worker，覆盖进程死在提交之后但还没开始DELETE的间隙，不引入第二套消息队列。

参考领券接口通过注解设置用户维度每秒5次，切面执行Redis滑动窗口脚本。CityLive使用可配置账号固定窗口（默认10秒5次），Redis Lua保证计数与首次TTL原子性；先查原单、429用HTTP状态与Retry-After明确表达；Redis失败继续MySQL。两者算法、错误策略和原单顺序均有明确区别。

## 一致性、重试及时间范围

缓存更新链路：商家身份校验 → 门店排他行锁 → 修改Shop + INSERT CacheDeleteTask → 一次COMMIT → 新事务锁任务 → Redis DELETE → 保存结果。更新提交失败不会留下任务；更新提交后立即尝试即使进程退出，pending任务也在MySQL。任务记录实际缓存键、原request ID、attempts、last_error、next_attempt_at、completed_at；成功后保留最后一次错误以供诊断，判断当前状态应看state。没有永久failed状态，按上限30秒退避持续重试。

worker轮询时用 `FOR UPDATE SKIP LOCKED` 取到期任务，一行一事务，防多进程同时处理；若DELETE成功但落库前崩溃，会安全再删一次。已经completed的任务不再次删除刚重建的缓存。该任务不依赖Redis Streams可用，执行放在通知循环前，错误处理与通知循环独立。

缓存未命中回填持有共享门店行锁，更新门店的排他锁须等待其结束；更新提交之后的缓存miss使用当前锁定读，避免旧快照回填。已有缓存hit可能读到修改前资料，因此不提供强一致读取。单次首次失败后默认约2秒+worker轮询/通知处理/排队/连接耗时才可能恢复；验收为便于截图设置4秒重试，精确耗时见JSON。不能承诺固定秒数SLA。持续删除失败时，该旧键最多留到自己的剩余TTL（默认60秒；hit不续期）；在途HTTP请求与已经打开的网页需另计，网页要刷新才取新资料。MySQL不可用时更新失败，不会声称业务保存成功。

领券链路：认证会话解析server user ID → 查(user_id,coupon_id)原单 → 找到则200返回 → 未找到执行原子Lua账号限流 → 429立即退出且回滚只读事务，未触碰库存 → 通过后原有MySQL行锁/有效期/库存条件UPDATE/订单唯一约束/outbox同事务。用户提供user_id会被输入校验422拒绝。失败的未领取尝试也计数；固定窗口边界可有短时突发；429本身不刷新TTL。并发请求在首单尚未提交时不保证先看到原单，但提交后的重试返回原订单。Redis ConnectionError/Timeout/ResponseError均记降级放行，库存正确性不依赖限流器。

## 真实代码入口（本版行号）

| 技术/功能 | 文件:行号 / 函数 |
|---|---|
| MySQL更新+任务同事务 | `app/commerce.py:61 update_shop`；`app/cache_tasks.py:13 enqueue_cache_delete` |
| 持久任务/到期索引 | `app/models.py:78 CacheDeleteTask`；`migrations/versions/cf721a091203_cache_delete_tasks.py:11 upgrade` |
| DELETE/退避/幂等 | `app/cache_tasks.py:27 _attempt`；`:48 attempt_cache_delete`；`:58 retry_cache_deletes` |
| 接入现有worker | `app/worker.py:10 main`，缓存任务循环在通知循环前 |
| cache-aside/共享锁 | `app/services.py:30 get_shop` |
| 账号限流Lua/降级 | `app/claim_limits.py:9 SCRIPT`；`:18 check_claim_limit` |
| 原单优先/库存事务 | `app/services.py:98 claim_coupon`；`app/api.py:144 claim` |
| 配置 | `app/config.py:20`，`.env.example`中CACHE_DELETE_RETRY/CLAIM_RATE项 |
| 门店任务查询归属 | `app/commerce.py:76 merchant_cache_tasks` |
| Vue保存/刷新任务 | `frontend/src/Workspaces.vue:23 saveShop`；`:84 门店缓存刷新` |
| Vue429提示 | `frontend/src/api.js:10`；`frontend/src/App.vue:37 claim` |
| 核销 | `app/commerce.py:147 redeem_order` |
| 验收注入/进程控制 | `scripts/cache_limit_acceptance.py`；`redis_fault_proxy.py`；`verify-cache-limits.ps1` |
| 真实Redis停止恢复 | `scripts/redis_process_acceptance.py`，限定127.0.0.1:16379并校验项目PID |

教学建议先解释一次更新中“为什么先COMMIT再DELETE、为什么任务必须同事务”，再用21点/22点快照看不一致窗口；随后沿领券路径解释原单、限流和库存锁的顺序。通过测试代表代码行为有证据，不代表使用者已掌握。

## 尚未验证及边界

- 本轮未重新执行完整全新目录安装；v0.3.0原生干净环境结果仅作历史记录。新迁移在专用测试库从空库执行到head、在原演示库增量执行均通过。
- 本机无Docker CLI/daemon，Compose真实构建/启动、Linux容器故障恢复待验；没有授权公网服务器、域名与TLS配置，外部HTTPS待验。
- 这里没有吞吐压测、生产延迟SLA或多地域一致性保证。有限固定窗口并非反作弊；Redis停止期间限流按要求降级。任务记录尚无归档策略，长期运行需制定保留期限。
