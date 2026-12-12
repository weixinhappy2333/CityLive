# CityLive 按真实业务流学习

代码路径：D:\codex\2026-12-02\li\outputs\citylive。先跑网页，再按下面顺序打开真实函数；通过测试不代表已经掌握。

| 顺序 | 从哪里点 / 发请求 | 阅读文件与函数 | 看哪条证据 |
|---|---|---|---|
| 1 查店 | /docs → GET /shop/12，再18和不存在编号 | api.shop_detail → db.get_db → services.get_shop → models.Shop | cache-paths.json；12/18同名分店 |
| 2 注册 | 登录弹窗 → 去注册 | accounts.register；schemas.Register；security.hash_password | 注册201、重复409、角色注入422 |
| 3 登录/退出 | 登录、点击用户名退出 | api.login → security.authenticate/issue_token/current_user；accounts.logout | 会话摘要、过期401、退出401、限频429 |
| 4 首管理员/商家 | init_admin命令 → 管理后台 | scripts.init_admin:create_first_admin；commerce.create_shop/create_merchant；security.admin_user/merchant_user | 空环境首管理员与重复初始化拒绝；lifecycle-admin.png |
| 5 发券/下架 | 商家后台填写时间与数量 → 保存草稿 → 发布 | schemas.CouponCreate；commerce.create_coupon/set_publication；services.coupon_dict | 发布前不可领；下架后新领409、原券仍可用 |
| 6 领券事务 | 用户点立即领取 | api.claim → services.claim_coupon；models.Coupon/Order/NotificationEvent | UPDATE后失败回滚；同用户原单重放；201/409 |
| 7 并发边界 | 两用户抢最后一张 | claim_coupon的券行锁、条件更新、uq_user_coupon | tests/test_business.py两个独立连接；merchant-lifecycle.json |
| 8 免复制核销 | 我的券包 → 申请核销 → 商家待核销列表确认 | commerce.request_redemption/pending_redemptions/confirm_redemption_request/complete_redemption/check_redeemable | 原订单申请时间幂等、本人404/本店403、并发200/409、双端5秒轮询；redemption-request/browser-http-mysql.json |
| 8.1 备用凭证入口 | 我的券包 → 查看凭证 → 商家凭证核销 | commerce.own_voucher/redeem_order；security.voucher_code/verify_voucher | 与待办确认共享行锁和核销函数，两入口竞争也仅成功一次 |
| 9 Vue请求 | 普通页面、管理后台、商家后台 | App.vue:login/claim/showVoucher/logout；Workspaces.vue:createMerchant/createCoupon/redeem；api.js | 浏览器真实request ID和JSON结果 |
| 10 缓存 | 查店两次 → 商家修改资料 → 再查 | services.get_shop；commerce.update_shop；cache_tasks.enqueue_cache_delete/attempt_cache_delete/retry_cache_deletes | 旧21点→数据库22点且缓存21点→后台删除→22点；重启恢复 |
| 10.1 慢读回填 | 对比读共享锁与更新排他锁 | services.get_shop；test_delayed_old_cache_fill_cannot_follow_update | 两个真实连接；更新等待旧读回填，之后删除旧键 |
| 10.2 账号限流 | 新领多次→429；重复原单→200 | api.claim；services.claim_coupon；claim_limits.check_claim_limit/SCRIPT | 先原单、后限流、再库存；另一账号与窗口恢复；Redis故障继续MySQL |
| 11 队列 | 领券后看通知/后台事件 | queue.publish_pending/consume_once/deliver_event/recover_published；worker | outbox事务、XADD/ACK、重复通知唯一、断线恢复 |
| 12 迁移与复现 | alembic upgrade head；clean_room | 三个迁移；scripts.initialize/init_admin/clean_room | 原字段摘要一致；新环境零用户；重启持久化 |

关键比较：领取截止决定“现在能否新领”；订单valid_from/valid_until决定“这张已领券现在能否使用”。它们不是同一窗口。券下架不修改订单期限；核销只允许claimed状态一次转为redeemed。

MySQL默认REPEATABLE READ：同一事务内普通SELECT可能沿用旧快照；并发业务用锁定读并刷新ORM对象。测试检查另一连接提交结果时先结束自己的旧事务再查询。可对照tests/test_merchant.py:test_two_connections_redeem_once。

本机启动、首管理员、三分钟演示、接口表见README。Docker与外部HTTPS仍待环境；不要把原生空环境验收说成已容器部署。

## 给教学聊天的接续说明

请基于上述路径的CityLive v0.5.0真实代码，用中文按请求的数据流讲解，每次引入少量术语，最多问一个短问题。先确认我能解释GET /shop/12，再逐步学习注册哈希、会话、商家归属、发券、领券事务、核销、缓存删除恢复、账号限流和通知队列。项目已通过58项MySQL/Redis测试和真实浏览器流程，这只代表实现证据，不代表我已经掌握。修改实现继续交给搭建聊天。

免复制核销教学顺序：`App.vue:requestRedemption` → `commerce.request_redemption` 的本人过滤与行锁 → `Order.redemption_requested_at` 如何避免重复待办 → `pending_redemptions` 的门店过滤与分页 → `Workspaces.vue:loadPending/confirmPending` 的定时刷新 → `confirm_redemption_request` 的行锁 → `complete_redemption/check_redeemable` 的状态/期限检查 → `App.vue:loadOrders` 读取已核销。申请仍保留 claimed 状态，`redemption_pending` 是派生标记；核销成功后才变为 redeemed。真实截图和函数行号见 [新版核销验收](REDEMPTION_REQUEST_ACCEPTANCE.md)。
