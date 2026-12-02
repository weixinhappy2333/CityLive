# 按真实请求学习 CityHub

这是实际代码入口清单，不是掌握程度证明。建议由教学聊天一次讲一条数据流；改代码继续在搭建聊天完成。

| 顺序 | 从哪里开始 | 实际文件与函数 | 观察什么 |
|---|---|---|---|
| 1 查店 | `/docs` 执行 `GET /shop/12`、`/shop/18`、不存在 ID | `app/api.py:shop_detail` → `app/db.py:get_db` → `app/services.py:get_shop` → `app/models.py:Shop` | URL 参数变 int、注入 Session、主键定位、ORM 对象转 JSON、404；同名不代表同一行 |
| 2 列表与参数 | `/shops?name=拾光&page=1&size=1` | `api.shops` → `services.list_shops` | Pydantic/Query 校验、参数化条件、COUNT/LIMIT/OFFSET、索引能支持什么 |
| 3 登录与权限 | `/auth/login` → Authorize → `/orders/me` | `app/security.py:verify_password/issue_token/current_user/admin_user` | 密码哈希、签名与过期、后端决定用户 ID；JSON 不接受伪造 user_id |
| 4 正常领券 | `POST /coupons/{id}/claim` | `api.claim` → `services.claim_coupon`；`models.Coupon/Order/NotificationEvent` | 先查重复单、券行锁、读取当前日期与归属、条件扣库存、建单、写事件、一次 commit |
| 5 失败与回滚 | 跑 `test_failure_after_decrement_rolls_back_inventory_and_order` | `tests/test_business.py`；`claim_coupon(after_decrement=...)` | 故障点在 UPDATE 后 INSERT 前；异常后 rollback，库存恢复，没有订单和事件；HTTP 不开放故障开关 |
| 6 并发边界 | 看 `evidence/concurrency.json` 和 `http-acceptance.json` | `test_two_independent_connections_race_last_coupon`、`test_concurrent_same_user_is_idempotent`；`scripts/acceptance.py:race` | 两条数据库连接、两个独立 HTTP 请求；行锁、唯一约束和重复请求各解决什么 |
| 7 Vue 请求 | 网页搜索、领券、打开券包 | `frontend/src/App.vue:loadShops/selectShop/claim/loadOrders` → `frontend/src/api.js:api`；`vite.config.js` | 点击事件、fetch、JSON、Authorization、开发代理、loading/错误/已领状态；最终数据来自 API |
| 8 缓存 | 连续两次 `/shop/12` | `services.get_shop/redis_client`；`tests/test_observability.py` | cache-aside、TTL、miss/hit/unavailable、命中时没有 shops SQL、断线回源；库存不缓存 |
| 9 持久事件与通知 | 领券后刷新通知 | `services.claim_coupon` → `app/worker.py:main` → `queue.publish_pending/consume_once/deliver_event` | outbox 与订单同事务；XADD/XREADGROUP/ACK；通知与 completed 同事务 |
| 10 中断与幂等 | `tests/test_notifications.py` | `test_real_redis_stop_and_restart_keeps_order_and_repairs_notification`、`test_duplicate_stream_message_creates_one_notification`、`recover_published` | 独立 Redis 真进程被停止/重启；queued 保留，重投后 completed；重复事件只有一条通知 |
| 11 可观测性 | 搜一个 request ID | `app/logging.py:event/request_id`、`api.trace`；`evidence/request-notification-trace.jsonl` | 同一请求 → order_id/event_id → 发布 → 消费 → 去重，耗时与错误类型 |

精确找定义：

```powershell
rg -n '^def |^async def |^class ' app tests scripts
```

注意 SQLAlchemy 的 `expire_on_commit=False` 和 MySQL `REPEATABLE READ`：长期复用一个测试 Session，内存对象或事务快照都可能是旧的。需要明确结束旧事务、失效对象或使用新 Session 后再验收其他连接写入的结果。API 每个请求和 worker 每次操作都用独立会话。

可复制给教学聊天：

```text
CityHub 已按 Python Web 后端范围实现，路径 D:\codex\2026-12-02\li\outputs\cityhub。
请先读 README.md、docs/TEACHING.md、docs/ACCEPTANCE.md，按第 1 步 GET /shop/12 的真实代码和数据流讲解。
我主学 Python 后端，第一项目是视频字幕问答 Agent。CityHub 不讲客服/RAG/MCP；重点是数据库事务、并发、缓存、队列和鉴权。
一次只讲一个小步骤、最多问一个短问题。不要把已生成代码或通过测试当成我已经掌握。需要修改时给我复制到搭建聊天的交接词。
```
