# CityHub 后端范围验收（2026-12-02）

本报告对应当前 Python Web 范围。所有业务数据均为自编演示数据。测试不是生产运行记录，也不代表学习者已经掌握对应知识。

## 当前结果

- 20 项 pytest：通过 20，失败 0，跳过 0。核心数据库用真实 MySQL，缓存/消息用真实 Redis。
- 两个独立 HTTP 请求抢最后一张券：一次 201、一次 409；库存 1→0，订单 0→1，通知事件 0→1。
- 重复请求：200 + 相同订单字段；库存、订单数量不再变化。
- 库存 UPDATE 后注入失败：库存 1→1，订单/事件/通知均保持 0。
- 真实 Redis 进程被停止、重启：中断期间订单已保存、库存为 0、事件 queued、通知 0；恢复后发布次数 1→2、completed、通知恰好 1 条。
- Vue/浏览器：真实登录、查店、查券、新券领取、本人订单、本人通知、标读、无结果、过期状态、403、移动端无横向溢出通过。
- `npm run build`、后端干净依赖 `pip check`、Alembic schema check 通过。
- Docker Compose：已写启动文件，YAML/服务依赖静态检查通过；本机缺少 Docker CLI/daemon 和 WSL 发行版，尚未实际构建/启动。此项不能写成“已通过容器验收”。

本机实测版本：Python 3.12.14、MySQL 8.0.26 InnoDB、Redis 5.0.14.1、Node v22.18.0、Vue 3/Vite 6。容器配置 MySQL 8.0.36、Redis 7.4.2，与本机原生版本分别标明。

## 技术、功能、入口与证据

| 技术 | 支撑的功能 | 真实文件 / 函数 | 已跑过的结果与证据 |
|---|---|---|---|
| FastAPI / Pydantic | 路由、参数范围、多余 JSON 字段拒绝、JSON 状态 | `app/api.py:shop_detail/shops/claim`，`Input/Claim` | 12/18 精确查店、不存在 404；非法输入 422；`tests/test_business.py`、`test_observability.py` |
| SQLAlchemy / MySQL | 主键查询、条件查询、数据库分页、实际 InnoDB | `app/services.py:get_shop/list_shops`；`app/models.py` | `http-acceptance.json` 的 shop_12/shop_18；`schema-indexes.json` |
| Alembic | 数据库可重建与旧初稿的业务数据保留 | `migrations/env.py`、两个版本迁移；`scripts/initialize.py` | 测试库从空库跑迁移；`alembic check` 无待生成差异；旧政策相关表迁除，业务表保留 |
| 事务 / 条件更新 / 行锁 | 库存、订单、通知事件同进同退 | `services.claim_coupon` | `http-acceptance.json:rollback`，`test_failure_after_decrement_rolls_back_inventory_and_order`；故障注入明确标为测试 |
| 唯一约束 | 同用户重复领券不多扣、重复通知不多建 | `Order.__table_args__`、`Notification.event_id`、`NotificationEvent.order_id` | `http-acceptance.json:retry/notification`；同用户并发测试 |
| MySQL 并发 | 两个用户抢最后一张券 | `tests/test_business.py:test_two_independent_connections_race_last_coupon`；`scripts/acceptance.py:race` | `concurrency.json` 含不同 connection_id；`http-acceptance.json:http_concurrency` 含真实两次响应与前后数据 |
| 后端鉴权 | 仅本人订单/通知，管理员事件 | `app/security.py:current_user/admin_user`；`services.own_order/mark_notification_read` | 未登录 401、普通用户管理 403、读别人订单/通知 404、伪造身份字段 422 |
| Redis cache-aside | 商家详情读缓存，故障回源 | `services.get_shop/redis_client` | `cache-paths.json`：三次请求累计 shops SELECT 为 `[1,1,2]`；对应 miss/hit/unavailable |
| Redis TTL | 缓存过期后重读 MySQL | `tests/test_notifications.py:test_cache_ttl_expires_in_real_redis` | 实际 TTL=1 秒，等 1.1 秒后 miss；无商家更新入口，不声称更新失效已测 |
| 事务 outbox | Redis 故障不影响已提交订单 | `NotificationEvent`、`services.claim_coupon`、`queue.publish_pending` | `redis-recovery.json` 的停止/恢复前后数据；真实进程中断，不是模拟成功 |
| Redis Streams | 异步发布、消费、ACK、重复消息 | `queue.ensure_group/publish_pending/consume_once/deliver_event` | 真 XADD→消费→通知入库；重复 XADD 只一条通知；`request-notification-trace.jsonl` |
| 重试 / 补发 | 发布异常保留、消息丢失补发、失败可查 | `queue.recover_published/deliver_event`，`api.retry_event` | 实测真实断线恢复；另有显式注入的消费 INSERT 故障、3 次上限、管理员重试测试；两者不混为真依赖中断 |
| Vue / Vite | 点击操作与真实 API 联调 | `frontend/src/App.vue`；`api.js:api`；`vite.config.js` | `browser-smoke.json` 记录 API 状态与 request ID；`browser-*.png`，没有拦截网络或固定接口返回 |
| 结构化日志 | 串联请求→事务→发布→消费→去重 | `app/logging.py:event`、`api.trace`、`queue` | `request-notification-trace.jsonl` 同一 request_id 和 order/event_id；耗时、错误类型可查 |
| 健康检查 | API 存活、MySQL/Redis 状态、业务/通知降级 | `api.liveness/readiness` | 实际 `/health/ready` 两依赖 ok；Redis 失败时业务可继续，通知延迟 |
| Git / 依赖锁 / Compose | 代码版本、复现入口 | `.gitignore`、锁文件、`compose.yaml`、`scripts/start-local.ps1` | 已建立本项目 Git；干净依赖可运行；启动脚本实测；容器运行未验收 |

## 证据文件

| 文件 | 内容 |
|---|---|
| `evidence/summary.json` | 实际版本、测试数量、阶段状态、未验证 Docker 的原因、102 号券仍剩 1 张的核对 |
| `evidence/pytest.xml` | pytest JUnit 原始结果 |
| `evidence/http-acceptance.json` | 真实 HTTP 两次响应、数据库前后、重试、过期、权限、缓存、通知 |
| `evidence/concurrency.json` | 独立数据库连接的 connection_id 与并发最终数据 |
| `evidence/redis-recovery.json` | 专用 Redis 真进程终止/重启后的订单和通知数据 |
| `evidence/cache-paths.json` | 通过 SQLAlchemy 监听实际执行的 shops SELECT 数量 |
| `evidence/request-notification-trace.jsonl` | 一次真实请求贯通通知全链路的结构化日志 |
| `evidence/schema-indexes.json` | 当前库实际引擎与索引导出 |
| `evidence/browser-smoke.json` | 浏览器实际请求列表与操作结果；密码/登录 token 不保存 |
| `evidence/browser-home.png` | 网页首页 |
| `evidence/browser-claimed.png` | 新领券后的状态 |
| `evidence/browser-orders.png` | 本人券包 |
| `evidence/browser-notifications.png` | 站内通知 |
| `evidence/browser-mobile.png` | 390px 页面检查 |

## 普通业务演示（约 3 分钟）

1. 打开网页，登录 alice。演示密码在本机 `DEMO_ACCESS.md`。
2. 搜索“拾光”，查看 12 号人民广场店与 18 号滨江店；编号是不同主键。
3. 选择 12 号店，查看数据库实时库存和 103 号已过期券；过期按钮不可领，直接 API 请求也返回 409。
4. 领取一张尚未领取的有效券。网页显示“已领取”，本人券包有订单；重复 HTTP 请求返回原单，不再扣库存。
5. 刷新站内通知，看到订单号与券有效期，标为已读。切换 bob，不能读取 alice 的订单或通知。
6. 在 `/docs` 或验收 JSON 查看状态码；用日志中的 request ID 跟踪事务、事件、消费。

102 号券初始且本次交付时仍剩 1 张，可自行演示抢券。`scripts/acceptance.py` 每次新建专用券来复跑并发，不消耗该张演示券。故障与并发完整复跑命令：`scripts/test.ps1`。

## 当前边界

这是单机演示服务；未做生产压测、跨地域部署、支付或真实商家接入。Streams 尚无按保留期清理策略，演示数据和验收专用券会增长；本项目不声称生产容量。没有商家更新 API，缓存只验证读路径和 TTL。登录为本地演示账户与签名 token，权限后端校验。Docker 是提供实现但运行环境待补验的部分。

实习材料可写“本机通过真实 MySQL/Redis 的事务、并发、缓存与异步通知测试”，不写“生产上线”“Docker 已实测”或“学习者已熟练掌握”。
