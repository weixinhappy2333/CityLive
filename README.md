# CityHub 商家优惠券与订单服务

Python Web 后端实习作品。已实现并在本机实测：查店 → 登录 → 领券 → 本人订单 → 异步站内通知。数据均为自编演示数据，非生产系统；实现和测试结果不代表学习者已经掌握。

项目绝对路径：`D:\codex\2026-12-02\li\outputs\cityhub`。2026-12-02 改为后端范围，保留已写业务与网页，当前运行依赖不含客服、模型、向量库或 MCP。

## 直接查看

| 入口 | 本机地址 / 文件 |
|---|---|
| Vue 网页 | http://127.0.0.1:15173 |
| FastAPI 文档 | http://127.0.0.1:18012/docs |
| 第一课 | http://127.0.0.1:18012/shop/12 |
| 健康检查 | http://127.0.0.1:18012/health/ready |
| 演示账号 | `alice`、`bob` 普通用户；`admin` 事件管理。密码仅在本机 `.env` 和 `DEMO_ACCESS.md`，不进入 Git |
| 教学路线 | [docs/TEACHING.md](docs/TEACHING.md) |
| 完整验收 | [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)；机器证据见 `evidence/` |

当前本机原生启动已实测。MySQL 独立端口 `13306`、Redis `16379`，现有系统服务 `3306/6379` 未被替换。原生依赖目录记录在被忽略的 `runtime/paths.json`，当前是 `D:\codex\2026-12-02\li\work\runtime`。

## 两个阶段的交付

| 阶段 | 已实现 | 已实测 | 外部环境 / 限制 |
|---|---|---|---|
| 一：核心业务 | FastAPI、MySQL、迁移、可重复种子、鉴权、本人订单、领券事务 | 两家同名分店、404、过期拒绝、库存扣减、失败回滚、两连接及两 HTTP 请求并发、同用户重试 | 原生 MySQL 8.0.26 InnoDB；演示账号与演示数据 |
| 二：工程闭环 | cache-aside、通知 outbox/Streams/消费者、权限、结构化日志、Vue、启动脚本、Compose | 缓存 miss/hit/断线回源/过期、真实 Redis 进程中断恢复、重复消息、真实浏览器完整操作、20 项 pytest | 原生 Redis 5.0.14.1；Compose 指向 Redis 7.4.2。主机没有 Docker/WSL 运行环境，容器构建与启动尚未验证 |

实际结果以 `evidence/summary.json`、`pytest.xml`、HTTP JSON 和页面操作记录为准。`compose.yaml` 已做 YAML 与服务依赖静态检查，不能把它写成 Docker 已跑通。

## Windows PowerShell 启动

当前机器可以直接执行：

```powershell
Set-Location D:\codex\2026-12-02\li\outputs\cityhub
.\scripts\start-local.ps1
```

脚本读取已记录的独立依赖目录，执行迁移和种子，隐藏窗口启动 API、worker、Vue，记录自身 PID。再次执行会检查端口及 worker，避免重复启动。已经实测该脚本启动后的网页闭环。

在另一台 Windows 上重新准备（Python **3.12**、Node **22**、MySQL **8.0** 服务端程序）：

```powershell
Set-Location D:\codex\2026-12-02\li\outputs\cityhub
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock.txt
.\.venv\Scripts\python.exe -m scripts.create_env
# MysqlBin 指服务端二进制目录；不会使用已有 3306 数据目录。
.\scripts\start-local.ps1 -RuntimeRoot D:\codex\cityhub-runtime `
  -MysqlBin 'C:\Program Files\MySQL\MySQL Server 8.0\bin'
```

脚本在独立目录初始化 MySQL；首次下载便携 Windows Redis 5.0.14.1，需要 GitHub 网络。Linux/Docker 使用下方 Redis 7 方案。原生 Redis 是实际服务端，不是替身。

如已有自己准备的独立 MySQL/Redis，可在 `.env` 配置连接，然后分别运行：

```powershell
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m scripts.seed
# 分别开三个终端，均在项目根目录：
.\.venv\Scripts\python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 18012
.\.venv\Scripts\python.exe -m app.worker
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

停止启动器记录的本项目进程：`.\scripts\stop-local.ps1`。该脚本核对 PID 的命令行，不停止系统 MySQL/Redis 服务。`.env` 不进 Git；不要把本机凭据放进报告或分享压缩包。

## Docker Compose（尚未在本机运行验证）

先停止占用相同端口的本项目原生服务，并安装能正常运行 Linux 容器的 Docker 引擎。

```powershell
.\scripts\stop-local.ps1
docker compose config --quiet
docker compose up --build -d
docker compose ps
docker compose logs --tail=100 api worker
```

Compose 包含 MySQL、Redis、迁移/种子一次性服务、API、worker、Nginx/Vue。业务/缓存数据用命名卷保存；Nginx `/api/` 代理到 API；网页与 API 端口和原生运行相同。初始化 SQL 以默认数据库用户 `cityhub` 授权独立的 `cityhub_test`；修改用户名时需同步修改该 SQL。

```bash
# Linux 容器内排查；不依赖容器里安装 curl
docker compose logs --tail=100 mysql redis migrate api worker frontend
docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/health/ready').read().decode())"
docker compose exec redis redis-cli XPENDING cityhub:notifications:v1 notification-workers
docker compose exec api cat runtime/events.jsonl
docker compose exec worker cat runtime/events.jsonl
```

`requirements.lock.txt` 锁定后端直接与传递依赖；`requirements-dev.lock.txt` 是独立干净环境安装后导出的开发依赖，未包含 Agent 库。前端有 `package-lock.json`。

## HTTP 与失败约定

| 方法与路径 | 身份 | 结果 |
|---|---|---|
| `GET /shop/12` | 公开 | 精确主键查单店；`X-Cache: miss/hit/unavailable` |
| `GET /shops?name=拾光&page=1&size=10` | 公开 | 名称前缀、编号 `shop_id`、区域 `district` 筛选与数据库分页 |
| `GET /shops/12/coupons` | 公开 | 动作时从 MySQL 读库存、有效期、available/state |
| `POST /auth/login` | 用户名和密码 | 签名 bearer token，有效期 8 小时 |
| `POST /coupons/101/claim` | 已登录 | 首次 `201`；重复 `200` 且同一订单；请求体仅允许 `shop_id` |
| `GET /orders/me?page=1&size=10` | 已登录 | 仅本人订单 |
| `GET /orders/{id}` | 已登录 | 仅本人；其他人/不存在均 `404` |
| `GET /notifications/me` | 已登录 | 仅本人通知，分页 |
| `POST /notifications/{id}/read` | 已登录 | 仅本人，重复标读保持相同已读时间 |
| `GET /admin/events` | 管理员 | 持久事件状态、发布/消费次数、错误类别、关联请求 ID |
| `POST /admin/events/{id}/retry` | 管理员 | 仅 failed 事件可重新入队；其他状态 `409` |

示例：

```powershell
Invoke-RestMethod http://127.0.0.1:18012/shop/12
Invoke-RestMethod 'http://127.0.0.1:18012/shops?shop_id=18'
# 请求体：POST /auth/login {"username":"alice","password":"本机演示密码"}
# 在 /docs 的 Authorize 中填登录返回的 access_token，不要在输出证据里保留 token。
# 带 Authorization: Bearer <token> 发 POST /coupons/101/claim：
# {"shop_id":12}
```

查店返回示例（来自真实请求，完整 JSON 见证据）：

```json
{"id":12,"name":"拾光咖啡","branch":"人民广场店","address":"演示市中山路12号（自编地址）","district":"中心区","is_open":true,"hours":"09:00–21:00","latitude":"31.2304","longitude":"121.4737"}
```

登录无效 `401`；管理员功能拒绝普通用户 `403`；门店/本人订单找不到 `404`；售罄、过期、尚未开始或门店不匹配 `409`；类型、范围或多余 JSON 字段错误 `422`。本版未用 `400`：格式错误归 `422`，不伪造所有状态码。未预期异常返回不含内部详情的 `500`，日志记录错误类型和 request ID。

## 数据库、索引与 SQL

| 表 | 主键 / 外键 / 约束 | 查询与索引 |
|---|---|---|
| users | id；username 唯一 | 登录按 username 定位 |
| shops | id；(name, branch) 唯一 | 主键精确区分 12/18；name 前缀与 district 筛选索引 |
| coupons | id；shop_id → shops；stock≥0 | shop_id 门店券列表；ends_at 用于日期筛选扩展；领取按主键加锁 |
| orders | id；user_id/coupon_id/shop_id 外键；(user_id,coupon_id) 唯一 | 唯一键防重复领取；(user_id,created_at) 本人订单时间查询，当前列表按 id 倒序并分页 |
| notification_events | 稳定 UUID 主键；order_id 唯一且外键；user_id 外键 | (state,next_attempt_at) 扫待发布/重试事件；order_id 对应一单一事件 |
| notifications | id；event_id 唯一且外键；order_id/user_id 外键 | event_id 防重复消费；(user_id,id) 本人通知倒序分页 |

实际 `information_schema` 与 `SHOW INDEX` 导出在 `evidence/schema-indexes.json`。当前这些表实际为 **InnoDB**。索引是否被具体查询选择还取决于优化器和数据量，不声称每次都命中；当前演示数据量很小。

ORM：`db.get(Shop, 12)`；对应参数化 SQL：

```sql
SELECT id, name, branch, address, district, is_open, hours, latitude, longitude
FROM shops WHERE id = 12;
```

领券主要对应：

```sql
SELECT * FROM coupons WHERE id = :coupon_id FOR UPDATE;
UPDATE coupons SET stock = stock - 1
WHERE id = :coupon_id AND shop_id = :shop_id
  AND stock > 0 AND starts_at <= :utc_now AND ends_at > :utc_now;
-- 同一事务随后 INSERT orders、INSERT notification_events，最后 COMMIT。
```

先持有券行锁，再获取当前时间和券字段，避免等待锁前的旧有效期/库存快照。任何建单或事件写入异常都回滚本次库存。重试先查唯一订单；并发的同用户提交还受数据库唯一约束保护。

## 缓存与通知的边界

商家详情采用 cache-aside，键 `cityhub:shop:v1:{id}`，TTL 默认 60 秒。没有商家更新入口，因此不声称做了更新后的失效。测试用 TTL=1 秒实际观察 miss → hit → 等待过期 → miss；SQL 事件监听证明缓存命中没有再次 SELECT shops。Redis 断线时查店回源；实时券库存、领取与订单从不依赖缓存。

领券事务同时创建 `notification_events`，请求不等待 Redis。worker 发布稳定 event_id 到 Stream，消费者查真实订单并创建通知。通知 INSERT 和事件 completed 是同一 MySQL 事务，提交后才 ACK。重复投递由事件行锁及 notifications.event_id 唯一约束保证一次效果。发布失败保留 queued，按 2/4/8…最多 30 秒间隔持续重试；发布过久无完成则补发；消费失败最多 3 次后 failed，管理员可显式重试。没有“端到端恰好一次投递”的声明。

Redis 暂停时，查店回源、订单照常提交/查询，通知延迟；恢复后持久事件补发。缓存不要求补发，消息通知要求持久恢复，两种故障处理不同。

`X-Request-ID` 连接网页请求、事务日志和事件，事件再连接消费者日志。结构化 JSON 日志在 `runtime/events.jsonl`，不记录密码、令牌、请求体。`evidence/request-notification-trace.jsonl` 是一次真实请求到通知、重复消息的关联日志。

## 复跑与演示

```powershell
.\scripts\test.ps1
```

依次执行真实 MySQL/Redis pytest、真实 TCP HTTP 验收、真实 Edge/Playwright 页面操作。pytest **仅重建独立 cityhub_test 库**；拒绝在其他库清表。`scripts/acceptance.py` 和浏览器脚本每次新增标为“验收专用”的券及相应订单，保留记录，不重置 102 号最后一张券。新机器浏览器未安装时运行 `python -m playwright install chromium`；本机使用已有 Edge。

普通演示：登录 alice → 搜 12 → 选人民广场店 → 领可用券 → 我的券包 → 刷新站内通知 → 标为已读。切换 bob 只能看到 bob 本人订单。12 与18同名但分店不同；103 为已过期券；102 首次初始化仅一张。种子只插入缺失数据，重复执行不会补库存、抹订单或更改密码。

主机未具备 Docker 引擎是当前唯一未完成的运行环境验收；已有原生闭环可用于演示。后续容器验收应保存 `docker compose ps`、健康检查及同一业务流程结果后，再更新验收报告。
