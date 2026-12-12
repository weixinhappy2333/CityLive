# CityLive 商家优惠券与订单服务 · v0.5.0

Python Web 后端作品：陌生用户注册 → 管理员开通商家 → 商家发布限量券 → 用户领取 → 顾客申请核销 → 商家确认 → 异步站内通知。使用 FastAPI、Pydantic、SQLAlchemy 2、MySQL InnoDB、Alembic、Redis Streams 和 Vue 3/Vite。业务数据为自编演示数据，未接支付或真实商家。

原有业务数据通过增量迁移保留。MySQL 使用 `cityhub` 业务库和 `cityhub_test` 测试库，Redis 前缀沿用 `cityhub:*`。

2026-12-12 增量交付：顾客在券到期前提交核销申请后，商家可在原到期时间加 5 分钟之前确认。两端显示同一截止时间，商家工作台自动高亮本店新申请。62 项测试通过，[真实网页核销证据](evidence/redemption-grace/browser-http-mysql.json)记录了到期 61 秒后确认成功的订单 #40。

2026-12-08 增量交付：免复制到店核销，顾客券包申请、本店商家待办确认，双方每 5 秒刷新。58 项真实 MySQL/Redis 测试通过；新订单 #39 完成真实双端网页验收，包含跨账号/跨店拒绝。新增可空申请时间字段和待办索引；原 35 笔订单及库存、通知原字段摘要不变。截图、HTTP/数据库证据、命令与教学入口见 [本次核销验收](docs/REDEMPTION_REQUEST_ACCEPTANCE.md)。

历史 v0.4.0（2026-12-03）：门店修改与缓存删除任务同事务提交，worker 自动重试；领券按认证账号限流，重复领取先返回原单。[缓存与限流报告](docs/CACHE_LIMIT_ACCEPTANCE.md) 保留当时的 50 项测试与故障验收记录。

## 运行入口

| 入口 | 地址 / 文件 |
|---|---|
| 网页（注册、登录、券包、角色后台） | http://127.0.0.1:15173/ |
| API 交互文档 | http://127.0.0.1:18012/docs |
| 查店教学第一课 | http://127.0.0.1:18012/shop/12 |
| 健康检查 | http://127.0.0.1:18012/health/ready |
| 本机开发演示账号 | `DEMO_ACCESS.md`，被 Git 忽略；正式环境不会自动初始化 |
| 教学顺序 / 函数入口 | [docs/TEACHING.md](docs/TEACHING.md) |
| 本次验收与证据 | [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)、`evidence/summary.json` |
| 简历候选条目 | [docs/RESUME.md](docs/RESUME.md) |

在 CityLive 仓库根目录运行：

```powershell
.\scripts\start-local.ps1
```

原生 MySQL `13306`、Redis `16379`，与系统服务 `3306/6379` 隔离。依赖位置在忽略的 `runtime/paths.json`。启动会迁移并按显式配置决定是否插入演示数据，不回填库存、不删除订单。v0.3.0到v0.4.0为增量升级，保留现有会话及业务数据；从更早的无会话表版本升级时旧签名令牌需重新登录，密码保留，旧密码哈希首次成功登录时升级。

## 新机器 / 无演示账号配置

需要 Python 3.12、Node 22、MySQL 8 服务端程序；Windows 原生启动脚本首次获取便携 Redis，需要 GitHub 网络。已经用全新目录、全新虚拟环境、独立空 MySQL/Redis 实测安装与完整流程。该结果属于原生环境，不代表 Docker 已验收。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock.txt
.\.venv\Scripts\python.exe -m scripts.create_env
# 默认 ENVIRONMENT=production，DEMO_SEED_ENABLED=false；不创建默认用户或商家。
.\scripts\start-local.ps1
# MySQL 安装位置不同时，通过 -MysqlBin 指定 bin 目录。
.\.venv\Scripts\python.exe -m scripts.init_admin --username myadmin
# 交互输入至少 10 字符密码，不把密码写进命令行参数。
```

首个管理员初始化使用 MySQL 命名锁；已存在管理员时拒绝再次初始化，不修改现有账号密码。也支持临时进程变量 `BOOTSTRAP_ADMIN_PASSWORD`，用于受控自动验收；不写入 `.env.example`。空环境登录管理员后，先在“管理后台”创建门店，再开通商家并绑定编号。普通网页注册只创建 `user`。

开发演示数据必须显式选择：`python -m scripts.create_env --demo`，再 `python -m scripts.initialize`。配置将改为 development，仅本机演示使用；production 与演示种子同时开启会拒绝启动。保留既有 `alice/bob/admin` 不等于正式部署会创建它们。

使用现成独立数据库时，在 `.env` 配置 `DATABASE_URL/REDIS_URL/SESSION_SECRET` 后运行：

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m scripts.init_admin --username myadmin
.\.venv\Scripts\python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 18012
# 另开终端：
.\.venv\Scripts\python.exe -m app.worker
# 前端终端：
Set-Location frontend
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1 --port 15173
```

前端 `/api` 由 Vite 代理至 API，同源访问；`API_PROXY_TARGET` 可覆盖后端地址。停止应用：`.\scripts\stop-local.ps1 -AppOnly`；全部停止：去掉 `-AppOnly`，仅停止脚本记录且核对过的进程树。

## 三分钟业务演示

1. 新浏览器点“登录 → 去注册”，创建普通用户。注册不允许指定 `role/shop_id`。
2. 管理员登录“管理后台”，为 12 号门店开通一个商家账号；空环境先创建门店。12 与 18 号是同名不同分店。
3. 商家登录“商家后台”，填写券名、总量 1、领取和使用时间，保存草稿，再点击“发布”。时间输入按浏览器本机时区转为 UTC。
4. 两个独立浏览器各注册用户并打开该券，同时领取；只有一单成功，另一个显示已售罄/冲突。重复成功请求返回原单，不再扣库存。
5. 获券用户“我的券包 → 申请核销”，页面显示“等待商家确认”。商家在“商家后台 → 待核销”核对顾客账号与订单后点击“确认核销”，用户券包自动显示已核销、操作人、时间。两端每 5 秒刷新，也有手动刷新入口；使用两个浏览器或独立浏览器会话分别登录。
6. 商家下架券只停止后续发放；已有且在使用期内的券仍能核销。查看本店领取/核销记录和用户站内通知。

演示截图不公开有效核销凭证。凭证属于持有即可到指定门店核验的秘密，后端只允许本人获取、已绑定商家使用；截图已遮罩。

### 亲手演示到期后确认

1. 用两个浏览器，或普通窗口和无痕窗口，分别登录顾客与绑定门店 12 的商家。顾客可在页面注册，商家由管理员开通。运行过验收脚本后，也可使用本机 `runtime/private/latest-redemption-grace-access.json` 中的 `customer` 和 `clerk`。
2. 商家打开“商家后台 → 新建限量券”，发放总量填 `1`。领取开始和使用开始设到已经过去的时间，领取截止与使用截止都设为约 2 分钟后。保存草稿并发布，留在商家后台。
3. 顾客到“发现好店”搜索 `12`，领新券，并在截止前打开“我的券包 → 申请核销”。商家顶部会自动出现高亮的“新申请”，两端显示相同的确认截止时间。
4. 等原使用截止时间过去，在确认截止之前点击该行的“确认核销”。顾客券包会自动显示“已核销”。如果想看超时，另发一张测试券，申请后等到确认截止，券包会变成“确认超时”，商家待办移除。

2026-12-12 实测：订单 #40 在北京时间 19:55:29 申请，券 19:56:11 到期，19:57:12 通过网页确认，确认截止为 20:01:11。真实 Edge、MySQL、Redis 验收见 [双端 HTTP 与数据库证据](evidence/redemption-grace/browser-http-mysql.json)。62 项 pytest 通过，[JUnit](evidence/redemption-grace/pytest.xml) 包含定时钟的边界测试。没有数据库结构变更。

## 主要接口与状态

| 方法 / 路径 | 权限 / 返回 |
|---|---|
| `POST /auth/register` | 公开；username 3–50 位小写字母/数字/下划线（规范为小写），密码 10–128；201 / 重名409；角色字段422 |
| `POST /auth/login`、`GET /auth/me`、`POST /auth/logout` | 服务器会话默认8小时，退出立即撤销；错误401、限频429并带 Retry-After |
| `GET /shop/{id}`、`GET /shops` | 公开；精确编号/名称前缀/区域，page/size分页；不存在404 |
| `GET /shops/{id}/coupons` | 公开；草稿不展示，已发布/下架状态与实时库存从 MySQL 读取 |
| `POST /coupons/{id}/claim {shop_id}` | 登录；先查原单200；新领取限频429 + Retry-After，成功201；业务冲突409 |
| `GET /orders/me`、`GET /orders/{id}` | 仅本人；别人或不存在同为404；claimed/upcoming/expired/redeemed |
| `GET /orders/{id}/voucher` | 仅本人；HMAC校验凭证，不出现在公开订单和商家记录列表 |
| `POST /orders/{id}/redemption-request` | 仅本人且原使用期内；重复申请200，保持首次申请时间和确认截止；别人或不存在404、到期或非可用状态409 |
| `GET /merchant/redemption-requests` | 本店尚可确认的有效申请，最近申请在前；page/size 分页，返回 `redemption_confirm_by` 和本次查询时间 `checked_at` |
| `POST /merchant/redemption-requests/{id}/confirm` | 商家本店；有效申请可在使用截止 + 5 分钟之前确认；成功200，跨店403，未申请/已核销/确认超时409，缺单404 |
| `POST /admin/shops` | 管理员创建门店；同名同分店409 |
| `POST /admin/merchants {username,password,shop_id}`、`GET /admin/merchants` | 管理员开通绑定门店商家/查看；缺店404、重名409 |
| `GET /merchant/shop`、`PATCH /merchant/shops/{id}` | 商家本店；跨店403，更新成功失效详情缓存 |
| `GET /merchant/cache-tasks` | 商家本店任务；pending/completed、尝试次数、最后错误和下次执行时间；page/size分页 |
| `POST/GET /merchant/coupons` | 商家本店；创建为草稿、列表分页；数量/领取/使用时间校验422 |
| `POST /merchant/coupons/{id}/publish`、`/withdraw` | 商家本店；发布与领券共用券行锁；过期发布409、跨店403 |
| `GET /merchant/orders` | 本店领取/核销记录，page/size，不返回凭证 |
| `POST /merchant/redeem {code}` | 商家；成功200；跨店403、过期/未到使用期/已核销409、伪造凭证422 |
| `GET /notifications/me`、`POST /notifications/{id}/read` | 本人通知；别人404；标读幂等 |
| `GET /admin/events`、`POST /admin/events/{id}/retry` | 管理员；失败事件手动重试，其他状态409 |

输入校验422，未登录401，角色/门店越权403，不存在404，业务冲突409，限频429；未知异常返回不含内部信息的500。请求 ID 在响应 `X-Request-ID` 和 JSON 日志里。

## 数据库、事务与权限

| 表 / 约束 | 用途 |
|---|---|
| users：username唯一、shop_id外键/索引 | 登录；商家绑定门店；角色只由后端/初始化决定 |
| shops：(name,branch)唯一、name/district索引 | 同名分店区分、编号定位、名称前缀与区域列表 |
| coupons：shop_id外键/索引、stock≥0 | 剩余量、发放总量、草稿/发布/下架、领取窗口和使用窗口 |
| orders：(user_id,coupon_id)唯一；用户/券/门店外键 | 一用户一券、库存事务；(user_id,created_at)本人列表、(shop_id,id)商家记录 |
| orders：voucher_nonce唯一、redeemed_by外键 | 随机凭证标识；固定valid_from/valid_until；核销时间和操作人 |
| orders：redemption_requested_at可空；(shop_id,status,redemption_requested_at)索引 | 原订单上的唯一申请记录；本店待核销排序与过滤；已核销后保留申请时间审计 |
| notification_events：order_id唯一、(state,next_attempt_at)索引 | 同事务outbox；可靠发布与恢复扫描 |
| notifications：event_id唯一、(user_id,id)索引 | 重复消息只产生一条通知；本人倒序分页 |
| auth_sessions：token_hash主键、user_id/expires_at索引 | 随机令牌只存SHA256摘要，退出删除；过期拒绝 |
| auth_throttles：HMAC bucket主键、expires_at索引 | MySQL持久限频，Redis中断也生效；不存明文账号/IP桶 |

领券：先查原单，再锁券读取当前窗口/发布状态，条件 UPDATE 库存、INSERT 订单和 outbox，同一事务提交。异常全部回滚；唯一约束兜住同用户并发。下架与领券锁同一券行；先取得锁并提交的一方决定当时是否可领。

```sql
SELECT * FROM coupons WHERE id=:coupon_id FOR UPDATE;
UPDATE coupons SET stock=stock-1
WHERE id=:coupon_id AND shop_id=:shop_id AND stock>0
  AND starts_at<=:utc_now AND ends_at>:utc_now AND publication_status='published';
-- INSERT orders（复制使用期限）; INSERT notification_events; COMMIT;
```

ORM 对应 `services.claim_coupon` 的 `select(Coupon).with_for_update()` 和 `update(Coupon).where(...).values(stock=Coupon.stock-1)`。教学查店 `db.get(Shop,12)` 对应 `SELECT ... FROM shops WHERE id=12`。

免复制核销由顾客本人在 `valid_from <= 当前时间 < valid_until` 内提交；服务端锁定订单，只写入第一次成功的 `redemption_requested_at`。商家的确认截止固定为 `valid_until + 5 分钟`，在截止秒前才能确认。确认时重新锁定同一订单，检查门店、首次申请时间、当前状态和确认截止后，提交核销时间与操作人。同一订单后续确认返回 409。凭证入口仍按原使用期限核销。券包和待确认列表读取同一个 `redemption_confirm_by`，由 5 秒轮询更新；超时订单在券包显示“确认超时”，从本店待办移除。商家工作台把自动刷新新收到的本店申请排在前面并高亮。后台标签页可能被浏览器延缓轮询，服务端始终按真实时间校验。

迁移 `d81208091001` 只新增可空申请字段与索引，不修改既有订单状态、使用期限、库存或通知。旧订单无需补填申请，仍可使用原凭证或在有效期内申请新流程。

迁移 `bd712f890120` 在已有表增列、回填，不重建业务表；旧券使用窗口取原领取窗口，发放总量=原剩余+历史订单；旧订单原有效截止不变。升级前 SQL 备份仅在忽略的 `runtime/private/`，公开证据只记录哈希/数量，不包含密码哈希或凭证。

## 密码、会话与日志

PBKDF2-SHA256 600,000 次与独立随机盐；兼容旧260,000次哈希并成功登录后升级。登录失败按账号5次/15分钟、IP30次/15分钟限频，使用 MySQL 行锁，Redis掉线仍执行；注册IP20次/小时。后台绑定门店不能由请求体冒用。仅接受实际连接来源IP，不盲信客户端伪造的 Forwarded 头；外部代理部署需另行确认来源IP策略。

令牌随机32字节、默认8小时，数据库仅存摘要；退出撤销当前会话。核销凭证含订单号、随机标识和HMAC签名；`SESSION_SECRET`至少32字符且不可用示例值。生产只支持显式管理员初始化，禁用演示种子。生产部署还需HTTPS验收；本地HTTP结果不等于公开部署成果。

JSON日志仅写白名单字段：request ID、order/event/shop/operator ID、缓存状态、耗时与错误类型，不写请求体、密码、Authorization、会话token、核销凭证。真实验收脚本检查这些值没有出现在应用日志。

## Redis 缓存与异步通知

详情 cache-aside：`cityhub:shop:v1:{id}`，TTL 默认60秒，Redis不可用回源MySQL。商家修改门店与新增待删任务同一次 MySQL 提交，提交后才执行 DELETE。失败写入次数、错误类型和下次时间；现有 worker 重试，进程重启后扫描 MySQL 恢复。DELETE 对不存在的键也算成功，完成任务重复执行不再删除新缓存。任务保存具体键名和原请求 ID。缓存未命中时持有门店行共享锁直到回填结束，防止慢读在更新删除之后回写旧资料。库存、资格、核销、订单始终查MySQL。

首次失败后默认2秒重试，后续4/8/16/30秒封顶，不限制总次数。正常 worker 的实际等待还包含轮询、通知处理、排队和 Redis/DB 耗时；不能承诺固定2秒内一致。对这次更新前已存在的旧缓存，持续删除失败时可见旧值直到其剩余 TTL 到期（默认最多60秒，命中不续期）；正常成功重试会提前清除。已经读取旧值的在途请求仍可能返回旧值。网页中已加载的资料需要用户刷新，不会自动推送更新。

领券限流使用 Redis Lua 原子 INCR + PEXPIRE，按 `CLAIM_RATE_PREFIX:{认证用户ID}` 计数：固定窗口从首次新领取请求开始，默认10秒内最多5次，跨券共享账号额度；被拒请求不会延长窗口。先查原订单，找到则200返回且不消耗额度；否则限流，超过返回429及 Retry-After，尚未执行库存 UPDATE 或订单 INSERT。通过后仍由 MySQL 行锁、条件更新和唯一约束保证业务正确。非法券号等业务失败也消耗新请求额度；并发首单尚未提交时另一个请求可能先被限流。Redis报错记录 `claim_rate_degraded` 并放行到 MySQL；关闭限流可设 `CLAIM_RATE_ENABLED=false`。这是一层削峰保护，不是库存或鉴权依据。

配置见 `.env.example` 的 `CACHE_DELETE_RETRY_*`、`CLAIM_RATE_*`，修改后重启 API/worker。网页入口：商家后台 → 门店资料/门店缓存刷新；用户发现好店 → 立即领取。429 显示等待秒数，不自动重发领取。

通知：领券事务落持久事件 → worker XADD稳定event_id → 消费者锁事件 → 通知INSERT和completed同事务提交 → ACK。唯一event_id防重复通知。发布失败保留queued，2/4/8…最多30秒间隔持续补发；消费失败3次转failed，管理员可重试；已发布超时补发。Redis故障只延迟通知，订单照常保存。

```powershell
Get-Content runtime\events.jsonl -Tail 30
Get-Content runtime\logs\api.stderr.log -Tail 30
Get-Content runtime\logs\worker.stderr.log -Tail 30
# request ID 或订单号在 events.jsonl 中定位事务、发布、完成记录。
```

## 复跑

```powershell
.\scripts\test.ps1
# 62项pytest + 缓存恢复/限流TCP与网页验收 + HTTP/网页/商家/免复制核销回归 + 导出证据。
# pytest仅重建专用cityhub_test，不清空主库；HTTP/网页每次新增验收账号/券/订单。
.\runtime\clean-venv\Scripts\python.exe -m scripts.redemption_request_acceptance
.\runtime\clean-venv\Scripts\python.exe -m scripts.redemption_request_acceptance --grace
# 使用真实短时券，按本机时间等待到期后 1 分钟，由店员在网页确认。
# 仅复跑新流程；新建自编免费券、顾客和商家；四张截图与HTTP/MySQL证据写入evidence/redemption-request。
.\runtime\clean-venv\Scripts\python.exe -m scripts.clean_room
# 复制源代码、重装锁定依赖、独立空库/Redis、禁用演示、首管理员、完整业务、故障恢复与重启持久化。
```

其他机器使用 `.venv\Scripts\python.exe` 代替本机clean-venv。干净环境脚本默认使用Windows已安装的MySQL程序，Redis路径从runtime/paths.json读取或传`--redis-server`。过程中不动主服务，退出停止自己启动的进程，工作数据留在`work/citylive-clean-*`供复查。它是原生环境验收，不是容器验收。

## Docker Compose / 外部部署待验

本机没有Docker CLI/daemon和可用WSL Linux环境，尚未实际构建/启动容器；无已授权测试服务器、域名与TLS配置，未部署外部HTTPS。具体状态见`evidence/deployment-status.json`，不可写成Docker已跑通或已上线。

可在有Linux容器环境的机器执行：

```powershell
python -m scripts.create_env
# 检查 .env：ENVIRONMENT=production、DEMO_SEED_ENABLED=false、随机凭据
# 先停止占用同端口的本项目原生进程
.\scripts\stop-local.ps1
docker compose config --quiet
docker compose up --build -d
docker compose ps
docker compose exec api python -m scripts.init_admin --username myadmin
```

服务：mysql、redis、migrate、api、worker、frontend；MySQL/Redis/API/前端有健康检查。MySQL/Redis命名卷持久化，API/worker分别有日志卷。数据库初始化仅首次空卷执行，后续由migrate升级。生产不要执行`docker compose down -v`。

```bash
docker compose logs --tail=100 mysql redis migrate api worker frontend
docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/health/ready').read().decode())"
docker compose exec redis redis-cli XPENDING cityhub:notifications:v1 notification-workers
docker compose exec api cat runtime/events.jsonl
docker compose exec worker cat runtime/events.jsonl
# 待实测：完整业务、restart前后数据库记录、Redis中断恢复、外部浏览器HTTPS。
```

`docker/mysql-init.sql`为默认cityhub用户授权cityhub_test；自定义用户时同步调整。Compose数据库URL覆盖为容器主机名，不直接使用本机127.0.0.1。分享当前源码包：`.\scripts\package.ps1`，排除.env、登录资料、运行数据；不会自动提交Git。
