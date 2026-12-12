# CityLive 简历候选条目

以下为实现与验收事实，投递前请只保留自己能解释的内容；不写生产上线或熟练掌握。

**CityLive 商家优惠券与订单服务｜Python 后端项目**
FastAPI · SQLAlchemy 2 · MySQL InnoDB · Alembic · Redis Streams · Vue 3

- 实现用户注册、管理员开通商家、商家发布/下架优惠券及到店核销流程；后端按角色与绑定门店限制操作，订单保存使用期限、核销时间和操作人。
- 将库存扣减、订单与通知事件写入同一MySQL事务，通过券行锁、库存条件更新及用户/券唯一约束处理超卖与重复请求；真实HTTP双请求抢最后一张券得到201/409，并发核销得到200/409。
- 将门店更新与缓存删除任务放入同一MySQL事务，提交后删除、失败由现有worker持久化退避重试；验证旧营业时间缓存保留、TTL到期前恢复、进程重启和重复执行。
- 使用Redis Lua实现认证账号领券限流，原订单优先返回；429请求不变更库存或订单，Redis故障降级后由MySQL保证业务一致性。基于outbox与Redis Streams异步发送站内通知，恢复与重复投递后通知仅生成一条。
- 通过50项真实MySQL/Redis测试与完整浏览器验收；v0.3.0另有全新依赖和独立空库初始化、注册发券核销及MySQL重启后持久化记录，v0.4.0尚未重跑整套干净安装。

证据：evidence/pytest.xml、cache-limit/acceptance.json、merchant-lifecycle.json、redemption-concurrency.json；历史clean-room/summary.json。50是当前可复跑测试用例数，不是并发容量、用户量或生产指标。Docker Compose已提供但未实际运行，外部HTTPS未验收，暂不列作已完成成果。
