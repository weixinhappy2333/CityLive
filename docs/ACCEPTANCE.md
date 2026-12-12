# CityLive 验收记录

## 当前 v0.5.0（2026-12-08）

58 项真实 MySQL/Redis 测试通过；新订单 #39 完成顾客申请、商家待办自动刷新、店员确认、顾客自动看到已核销。跨账号/跨门店、重复请求、并发确认、旧数据迁移兼容验证见 [免复制核销报告](REDEMPTION_REQUEST_ACCEPTANCE.md)。当前 JUnit 和网页/HTTP/数据库证据在 `evidence/redemption-request/`。Docker、外部 HTTPS 和新版独立空环境未在本轮重验。

## 历史 v0.4.0（2026-12-03）

50 项 pytest 全部通过；门店缓存删除恢复、worker 重启、账号限流、429 实际网页提示与完整发券到核销流程已验收。详见 [本次完整报告](CACHE_LIMIT_ACCEPTANCE.md)、`evidence/cache-limit/` 与更新后的 `evidence/summary.json`。本轮没有把旧版本的干净安装、Docker 或外部 HTTPS 当作新版已验证结果。

## 历史 v0.3.0 验收（2026-12-02）

所有记录来自本机自编演示数据。已实现与学习掌握分别判断；这里不声称生产上线。

## 第一阶段：实际通过

- **40 项 pytest 通过，失败0、跳过0**，真实 MySQL InnoDB / Redis。JUnit：`evidence/pytest.xml`。有1条第三方 TestClient 弃用警告，不影响本次运行；升级依赖时需处理。
- 增量迁移前后原字段摘要一致、记录数一致：{'users': 3, 'shops': 3, 'coupons': 12, 'orders': 6, 'notification_events': 6, 'notifications': 6}。见 `upgrade-before.json` / `upgrade-after.json`；旧订单已补齐凭证和使用起始时间。SQL备份不公开，仅在忽略的runtime/private。
- **真实浏览器**：管理员开通商家 → 商家创建草稿并发布1张 → 两个新用户自行注册 → 同时点击领取得到201/409 → 获券者查看凭证 → 下架 → 原单仍能核销 → 券包显示已核销 → 通知送达 → 退出后旧会话401。
- **真实独立TCP HTTP请求**：另一张最后一券201/409；同单并发核销200/409。MySQL前后见 `merchant-lifecycle.json:tcp_concurrency`。
- 独立数据库连接核销200/409，connection_id不同；见 `redemption-concurrency.json`。行锁后重新读取状态，无重复核销。
- 重复注册409、普通注册注入role/shop_id被422拒绝、跨店管理403、跨店核销403、非本人凭证404、重复领取200同原单、重复核销409、过期/未到使用期409、伪造凭证422。
- 门店更新真实Redis缓存失效后miss，再读hit；原缓存故障回源、TTL过期、回滚/防超卖、消息重复效果仍通过。
- 旧网页/HTTP业务回归仍通过；前端生产构建、pip check、Alembic check通过。
- 密码使用600000次PBKDF2并兼容升级旧哈希；令牌只存SHA256摘要、过期/退出失效；登录失败限频返回429。真实验收检查密码、会话token、完整凭证没有进入应用日志。

## 第二阶段：实际通过与待验

`evidence/clean-room/summary.json`：

1. 新目录复制源码；新Python虚拟环境安装requirements-dev.lock.txt；pip check；npm ci与生产构建。
2. 新建独立空MySQL、独立Redis；全部Alembic迁移；production/DEMO_SEED_ENABLED=false；users/shops初始均0。
3. 显式创建首管理员；第二次初始化被拒绝，不覆盖原账号。管理员创建门店后完整浏览器发券到核销通过。
4. 终止该环境自己的真实Redis进程，成功领券且订单可查询，库存0、通知0、queued带发布失败次数；缓存回源，健康报告degraded但业务可用。
5. Redis恢复后事件completed，重复XADD后通知仍恰好1条。
6. 重启该环境自己的MySQL/API/worker，库存、订单、通知记录逐项一致，健康200，原会话还能读取本人订单。

**边界**：这些是Windows原生空环境结果。当前无Docker CLI/daemon，Compose只验证了YAML、服务依赖、健康检查配置与持久卷，**容器构建/启动未验证**。无已授权服务器/域名/TLS环境，**外部HTTPS未验证**。详细待验记录：`deployment-status.json`。没有把原生结果写成容器结果。

## 能力、功能、代码和证据

| 技术 | 功能 | 文件和函数 | 实测证据 |
|---|---|---|---|
| FastAPI/Pydantic | 注册与字段边界 | app/accounts.py:register；app/schemas.py:Register | test_register_duplicate_and_role_injection；网页注册 |
| PBKDF2/会话摘要/MySQL限频 | 登录、退出、过期、失败限频 | app/security.py:authenticate/current_user/lock_rate_buckets | test_logout_expiry_and_hashed_sessions、test_login_rate_limit_and_window_recovery |
| 后端角色+外键门店归属 | 管理员开商家，商家管本店 | app/commerce.py:create_merchant/update_shop；merchant_user | lifecycle-admin.png；跨门店403测试 |
| SQLAlchemy/MySQL | 发券、发布、下架和实时库存 | commerce.create_coupon/set_publication；services.public_coupons | lifecycle-published.png；test_draft_publish_withdraw_existing_order_still_usable |
| 事务/行锁/唯一键 | 领券、订单、outbox同进退 | services.claim_coupon；models.Order | http-acceptance.json；concurrency.json；40项测试 |
| HMAC凭证/订单行锁 | 本人凭证、核销状态、并发一次成功 | commerce.own_voucher/redeem_order；security.voucher_code | merchant-lifecycle.json；redemption-concurrency.json |
| Alembic | 旧业务数据保留与新字段回填 | migrations/versions/bd712f890120_merchant_redemption.py | upgrade-before/after.json；alembic check |
| Redis cache-aside | 查店缓存、更新失效、故障回源 | services.get_shop；commerce.update_shop | cache-paths.json；test_shop_update_invalidates_real_redis |
| Redis Streams/outbox | 领券通知、重复消费、故障补发 | queue.publish_pending/consume_once/deliver_event | redis-recovery.json；clean-room/summary.json |
| Vue3/Vite | 用户、管理员、商家实际操作 | App.vue；Workspaces.vue；api.js | merchant-lifecycle.json请求列表；页面截图 |
| JSON日志/request ID | HTTP、事务、核销、通知关联 | logging.event；api.trace | request-notification-trace.jsonl；敏感值审计 |
| 锁定依赖/原生隔离进程 | 干净环境可重建、重启持久化 | scripts/clean_room.py | clean-room/summary.json |
| Docker Compose | 容器定义/健康检查/持久卷 | compose.yaml、Dockerfile、frontend/Dockerfile | 静态通过；实际构建启动待环境 |

## 页面与原始证据

- `lifecycle-admin.png`：网页开通商家。
- `lifecycle-published.png`：商家草稿创建与发布。
- `lifecycle-winner.png`：最后一张券的获券结果。
- `lifecycle-voucher-masked.png`：本人凭证入口，完整凭证已遮罩。
- `lifecycle-redeemed.png`：核销时间、操作人和本店记录。
- `lifecycle-mobile.png`：移动端通知无横向溢出。
- `merchant-lifecycle.json`：页面HTTP列表、领券/核销并发响应、数据库前后、拒绝状态。
- `summary.json`：本次总览，关联40项JUnit、版本、原生空环境和迁移结果。
- `schema-indexes.json`：实际表引擎与索引，包含新增会话和限频表；不导出会话数据。
- `clean-room/`：新目录、新依赖、新库、新Redis的独立证据和截图。

## 三分钟展示

按README的六步操作。当前主环境演示密码在本机DEMO_ACCESS.md，最新验收商家/新用户资料在runtime/private/latest-acceptance-access.json（被Git忽略）。建议自行新建一张数量1的券，不消耗102号初始教学券。每次验收新增专用账号与券，保留其记录，不清空主库。

## 现有限制

单机学习演示，无生产压测、支付、真实商家或外部部署证明。暂不提供改密、找回密码、商家改绑/封禁、核销撤销；商家账号一店绑定，券数量与日期创建后固定。会话/限频过期行和Stream尚无定时清理策略，验收数据会增长；上线前应补运维策略。门店资料缓存允许TTL内短暂旧值，库存/订单/核销不依赖缓存。公网反向代理部署仍需HTTPS与真实来源IP限频策略验证。
