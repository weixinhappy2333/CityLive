<script setup>
import {ref, computed, onMounted} from 'vue'
import {api} from './api'
const shops=ref([]), selected=ref(null), coupons=ref([]), orders=ref([]), notifications=ref([]), events=ref([])
const total=ref(0), page=ref(1), search=ref(''), tab=ref('explore'), busy=ref(false), error=ref(''), notice=ref('')
const token=ref(sessionStorage.getItem('cityhub-token')||''), user=ref(null), loginOpen=ref(false)
const username=ref('alice'), password=ref(''), loggingIn=ref(false), claimBusy=ref(null)
const claimed=computed(()=>new Set(orders.value.map(o=>o.coupon_id)))
const unread=computed(()=>notifications.value.filter(n=>!n.read_at).length)
const title=computed(()=>({explore:'发现好店',orders:'我的券包',notifications:'站内通知',admin:'通知事件'})[tab.value])
async function run(fn){error.value='';try{await fn()}catch(e){error.value=e.message}}
async function loadShops(){busy.value=true;selected.value=null;coupons.value=[];notice.value='';await run(async()=>{
  const params=new URLSearchParams({page:page.value,size:6})
  if(search.value.trim())params.set(/^\d+$/.test(search.value.trim())?'shop_id':'name',search.value.trim())
  const data=await api('/shops?'+params);shops.value=data.items;total.value=data.total
});busy.value=false}
async function selectShop(shop){selected.value=shop;coupons.value=[];busy.value=true;await run(async()=>{
  selected.value=await api('/shop/'+shop.id);coupons.value=(await api('/shops/'+shop.id+'/coupons')).items
});busy.value=false}
async function loadOrders(){if(!token.value)return;await run(async()=>{orders.value=(await api('/orders/me?size=50',{token:token.value})).items})}
async function loadNotifications(){if(!token.value)return;await run(async()=>{notifications.value=(await api('/notifications/me?size=50',{token:token.value})).items})}
async function login(){loggingIn.value=true;await run(async()=>{
  const data=await api('/auth/login',{method:'POST',body:{username:username.value,password:password.value}})
  token.value=data.access_token;user.value=data.user;sessionStorage.setItem('cityhub-token',token.value)
  password.value='';loginOpen.value=false;orders.value=[];notifications.value=[];await loadOrders();await loadNotifications()
});loggingIn.value=false}
function logout(){token.value='';user.value=null;orders.value=[];notifications.value=[];events.value=[];sessionStorage.removeItem('cityhub-token');tab.value='explore'}
async function claim(c){if(!user.value){loginOpen.value=true;return}claimBusy.value=c.id;await run(async()=>{
  const data=await api('/coupons/'+c.id+'/claim',{method:'POST',body:{shop_id:selected.value.id},token:token.value})
  notice.value=data.replayed?'已经领过，已找到原订单。':'领取成功！订单已保存，站内通知稍后送达。'
  await loadOrders();await selectShop(selected.value)
});claimBusy.value=null}
async function markRead(n){await run(async()=>{await api('/notifications/'+n.id+'/read',{method:'POST',token:token.value});await loadNotifications()})}
async function loadEvents(){await run(async()=>{events.value=(await api('/admin/events',{token:token.value})).items})}
async function retry(e){await run(async()=>{await api('/admin/events/'+e.id+'/retry',{method:'POST',token:token.value});await loadEvents()})}
function couponLabel(c){return claimed.value.has(c.id)?'已领取':c.state==='expired'?'已过期':c.state==='upcoming'?'未开始':c.state==='sold_out'?'已售罄':claimBusy.value===c.id?'领取中…':'立即领取'}
function date(s){return new Date(s).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}
onMounted(async()=>{await loadShops();if(token.value){await run(async()=>{user.value=await api('/auth/me',{token:token.value})});if(user.value){await loadOrders();await loadNotifications()}}})
</script>
<template>
<div class="shell">
  <aside class="sidebar">
    <a class="brand" href="#" @click.prevent="tab='explore'"><span class="brandmark">C<span>↗</span></span>CityHub<span class="branddot">.</span></a>
    <div class="city"><span>◎</span> 演示市 <small>DEMO CITY</small></div><p class="navlabel">你的城市生活</p>
    <button :class="['navitem',{active:tab==='explore'}]" @click="tab='explore'">◈ <span>发现好店</span><b>↗</b></button>
    <button :class="['navitem',{active:tab==='orders'}]" @click="tab='orders';loadOrders()">▣ <span>我的券包</span><small>{{orders.length}}</small></button>
    <button :class="['navitem',{active:tab==='notifications'}]" @click="tab='notifications';loadNotifications()">♧ <span>站内通知</span><small>{{unread}}</small></button>
    <button v-if="user?.role==='admin'" :class="['navitem',{active:tab==='admin'}]" @click="tab='admin';loadEvents()">⚙ <span>通知事件</span></button>
    <div class="sidebar-note"><span class="spark">✳</span><h3>好生活，在附近。</h3><p>逛一家小店，<br>发现城市的小确幸。</p><div class="line-art">⌂ ─ ⌂ ─ ⌂</div></div>
    <div class="profile"><div class="avatar">{{user?.username?.slice(0,1).toUpperCase()||'访'}}</div><div><strong>{{user?.username||'欢迎来逛逛'}}</strong><small>{{user?'演示账号 · '+user.role:'登录后领取优惠'}}</small></div></div>
  </aside>
  <main>
    <header><span>城市探索 <span class="slash">/</span> {{title}}</span><div class="header-actions"><span class="demo-badge"><i></i> 自编演示数据</span><button class="outline" @click="user?logout():loginOpen=true">{{user?user.username+' · 退出':'登录'}}</button></div></header>
    <div v-if="error" role="alert" class="alert error">{{error}}<button @click="error=''">×</button></div>
    <div v-if="notice" role="status" class="alert success">{{notice}}<button @click="notice=''">×</button></div>
    <section v-if="tab==='explore'">
      <div class="hero"><div><p class="eyebrow">DISCOVER YOUR NEIGHBORHOOD</p><h1>把日常，过成<span>好时光。</span></h1><p class="hero-desc">街角咖啡、轻食午后，还有刚刚好的优惠。<br>下一站，从一家好店开始。</p><a href="#shop-list" class="hero-link">去发现城市好店 <span>↗</span></a></div><div class="hero-art" aria-hidden="true"><div class="orb orb1"></div><div class="ticket-art"><span>CITY GOOD LIFE</span><strong>一份小确幸</strong><em>从这里出发 ↗</em></div><div class="cup"><div class="coffee"></div></div><div class="art-star">✳</div><div class="tiny-label">LOCAL FINDS<br>GOOD TIMES.</div></div></div>
      <div class="section-heading" id="shop-list"><div><p class="eyebrow">CURATED LOCAL FINDS</p><h2>城市的好去处 <span>{{total}} 家</span></h2></div><span class="muted">每家分店都有独立编号</span></div>
      <form class="searchbar" @submit.prevent="page=1;loadShops()"><span>⌕</span><input aria-label="搜索商家" v-model="search" placeholder="搜一搜商家名称或门店编号，如 12"><button>搜索好店 ↗</button></form>
      <p class="muted" v-if="busy">正在加载门店数据…</p><div class="empty" v-else-if="!shops.length">没有找到相关门店，换个名称或编号试试。</div>
      <div class="shop-grid"><button v-for="s in shops" :key="s.id" :data-testid="'shop-'+s.id" :class="['shop-card',{selected:selected?.id===s.id}]" @click="selectShop(s)"><div :class="['shop-visual','tone-'+s.id]"><span class="shop-type">{{s.id===25?'FRESH & GREEN':'COFFEE & SLOW LIFE'}}</span><div class="shop-glyph">{{s.id===25?'❋':'☕'}}</div><span class="shop-id">NO. {{s.id}}</span><span class="visual-arrow">↗</span></div><div class="shop-info"><div class="shop-title"><h3>{{s.name}}</h3><span :class="['open-badge',{closed:!s.is_open}]">{{s.is_open?'营业中':'休息中'}}</span></div><p>{{s.branch}} · {{s.district}}</p><div class="shop-bottom"><span>⌖ 门店 {{s.id}}</span><b>查看优惠 →</b></div></div></button></div>
      <div class="pagination" v-if="total>6"><button :disabled="page===1" @click="page--;loadShops()">上一页</button><span>{{page}}</span><button :disabled="page*6>=total" @click="page++;loadShops()">下一页</button></div>
      <section v-if="selected" class="detail"><div class="section-heading"><div><p class="eyebrow">YOUR NEXT STOP · NO. {{selected.id}}</p><h2>{{selected.name}} <small>{{selected.branch}}</small></h2></div><button class="outline" @click="selectShop(selected)">刷新库存 ↻</button></div><p class="muted">⌖ {{selected.address}} <span class="slash">/</span> 营业时间 {{selected.hours}}</p><div class="coupons"><article v-for="c in coupons" :key="c.id" class="coupon" :data-testid="'coupon-'+c.id"><div class="coupon-stamp">券<span>COUPON</span></div><div class="coupon-content"><h3>{{c.title}}</h3><p>剩余 <strong>{{c.stock}}</strong> 张 · 截止 {{date(c.ends_at)}}</p></div><button :disabled="claimBusy===c.id||claimed.has(c.id)||!c.available" @click="claim(c)">{{couponLabel(c)}}</button></article><p v-if="!coupons.length" class="muted">这家门店暂时没有优惠券。</p></div></section>
    </section>
    <section v-else-if="tab==='orders'" class="page-content"><p class="eyebrow">LITTLE PERKS, ALL YOURS</p><h1>我的券包<span class="branddot">.</span></h1><p class="muted">每一张，都是下一次出发的理由。仅显示当前账号订单。</p><button v-if="!user" @click="loginOpen=true">登录查看本人订单</button><button v-else class="outline" @click="loadOrders">刷新券包</button><div v-if="user&&!orders.length" class="empty">券包还是空的，去发现好店领取第一张优惠吧。</div><article class="order-row" v-for="o in orders" :key="o.id"><div class="coupon-stamp">券</div><div><h3>门店 {{o.shop_id}} · 优惠券 {{o.coupon_id}}</h3><p>订单 #{{o.id}} · 有效期至 {{date(o.valid_until)}}</p></div><span class="open-badge">{{o.status==='expired'?'已过期':'待使用'}}</span></article></section>
    <section v-else-if="tab==='notifications'" class="page-content"><p class="eyebrow">A LITTLE GOOD NEWS</p><h1>站内通知<span class="branddot">.</span></h1><p class="muted">领券成功后，通知异步送达。订单可先在券包查看。</p><button v-if="!user" @click="loginOpen=true">登录查看本人通知</button><button v-else class="outline" @click="loadNotifications">刷新通知</button><div v-if="user&&!notifications.length" class="empty">还没有通知。刚刚领券的话，可以稍后刷新。</div><article class="order-row" v-for="n in notifications" :key="n.id"><div class="coupon-stamp">♧</div><div><h3>{{n.title}} <span class="open-badge">{{n.read_at?'已读':'未读'}}</span></h3><p>{{n.body}}</p><small class="muted">{{date(n.created_at)}}</small></div><button class="outline" v-if="!n.read_at" @click="markRead(n)">标为已读</button></article></section>
    <section v-else-if="tab==='admin'" class="page-content"><p class="eyebrow">DELIVERY WORKSPACE</p><h1>通知事件<span class="branddot">.</span></h1><p class="muted">管理员可查看发布、重试和完成情况。状态以数据库记录为准。</p><button class="outline" @click="loadEvents">刷新事件</button><article class="task-row" v-for="e in events" :key="e.id"><span>{{e.state==='completed'?'●':'◷'}} {{e.state}}</span><div>订单 #{{e.order_id}}<small>{{e.id}}</small><small>请求 {{e.request_id}}</small></div><span>发布 {{e.publish_attempts}} 次 · 消费 {{e.delivery_attempts}} 次 {{e.last_error||''}}</span><button v-if="e.state==='failed'" @click="retry(e)">重试</button></article><p v-if="!events.length" class="empty">尚无领券通知事件。</p></section>
    <footer><span>CityHub · 商家优惠券与订单服务</span><span>学习与作品演示 / 所有数据均为自编</span></footer>
  </main>
  <div class="modal-backdrop" v-if="loginOpen" @click.self="loginOpen=false"><form class="login-modal" @submit.prevent="login"><button class="close" type="button" @click="loginOpen=false">×</button><p class="eyebrow">WELCOME TO CITYHUB</p><h2>开启你的城市生活。</h2><p class="muted">使用本地演示账号登录</p><label>账号<input aria-label="账号" v-model="username" autocomplete="username" placeholder="alice / bob / admin"></label><label>密码<input aria-label="密码" v-model="password" type="password" autocomplete="current-password" required></label><p v-if="error" role="alert" class="error">{{error}}</p><button :disabled="loggingIn">{{loggingIn?'登录中…':'登录 ↗'}}</button></form></div>
</div>
</template>
