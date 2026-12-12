<script setup>
import {ref, onMounted, onUnmounted} from 'vue'
import {api} from './api'
const props=defineProps({mode:String,user:Object,token:String})
const emit=defineEmits(['notice','error'])
const busy=ref(false), shop=ref(null), shops=ref([]), merchants=ref([]), coupons=ref([]), records=ref([])
const couponPage=ref(1),recordPage=ref(1),couponTotal=ref(0),recordTotal=ref(0)
const merchant=ref({username:'',password:'',shop_id:12})
const newShop=ref({name:'',branch:'',address:'',district:'',hours:'09:00–21:00',is_open:true})
const code=ref(''),lastRedeemed=ref(null)
const cacheTasks=ref([])
const pending=ref([]),pendingPage=ref(1),pendingTotal=ref(0),pendingError=ref('')
const newRequestIds=ref(new Set())
let pendingRefresh,pendingTimer,disposed=false,lastPendingCheck,previousFirstPage=new Set()

async function loadPending(){
  if(disposed)return
  if(pendingRefresh)return pendingRefresh
  pendingRefresh=refreshPending()
  try{await pendingRefresh}finally{pendingRefresh=null}
}

async function refreshPending(){
  try{
    const first=await call('/merchant/redemption-requests?size=10&page=1')
    if(disposed)return
    const currentIds=new Set(first.items.map(o=>o.id))
    const arrivals=lastPendingCheck ? first.items.filter(o=>
      !previousFirstPage.has(o.id)&&o.redemption_requested_at>=lastPendingCheck) : []
    const highlighted=new Set([...newRequestIds.value].filter(id=>currentIds.has(id)))
    for(const order of arrivals)highlighted.add(order.id)
    newRequestIds.value=highlighted
    lastPendingCheck=first.checked_at
    previousFirstPage=currentIds
    if(arrivals.length)pendingPage.value=1
    pendingPage.value=Math.min(pendingPage.value,Math.max(1,Math.ceil(first.total/10)))
    const data=pendingPage.value===1 ? first : await call('/merchant/redemption-requests?size=10&page='+pendingPage.value)
    if(!disposed){pending.value=data.items;pendingTotal.value=data.total;pendingError.value=''}
  }catch(e){if(!disposed)pendingError.value=e.message}
}

async function confirmPending(o){
  await run(async()=>{
    try{
      lastRedeemed.value=await call('/merchant/redemption-requests/'+o.id+'/confirm',{method:'POST'})
      emit('notice','核销成功，订单 #'+o.id+' 已记录操作人和时间。')
      await loadRecords()
    }finally{
      await pendingRefresh
      await loadPending()
    }
  })
}
async function loadCacheTasks(){cacheTasks.value=(await call('/merchant/cache-tasks?size=5')).items}
function localTime(offset){const d=new Date(Date.now()+offset);return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16)}
const coupon=ref({title:'',quantity:1,starts_at:localTime(-60000),ends_at:localTime(86400000),use_starts_at:localTime(-60000),use_ends_at:localTime(7*86400000)})
async function run(fn){if(busy.value)return;busy.value=true;emit('error','');try{await fn()}catch(e){emit('error',e.message)}finally{busy.value=false}}
function call(path,options={}){return api(path,{...options,token:props.token})}
async function loadAdmin(){shops.value=(await call('/shops?size=50')).items;merchants.value=(await call('/admin/merchants?size=50')).items}
async function loadCoupons(){const data=await call('/merchant/coupons?size=10&page='+couponPage.value);coupons.value=data.items;couponTotal.value=data.total}
async function loadRecords(){const data=await call('/merchant/orders?size=10&page='+recordPage.value);records.value=data.items;recordTotal.value=data.total}
async function loadMerchant(){shop.value=await call('/merchant/shop');await loadPending();await loadCoupons();await loadRecords();await loadCacheTasks()}
async function createShop(){await run(async()=>{const data=await call('/admin/shops',{method:'POST',body:newShop.value});merchant.value.shop_id=data.id;emit('notice','门店已创建，编号 '+data.id+'，可开通绑定该门店的商家。');await loadAdmin()})}
async function createMerchant(){await run(async()=>{const data=await call('/admin/merchants',{method:'POST',body:{...merchant.value,shop_id:Number(merchant.value.shop_id)}});merchant.value.password='';emit('notice','商家 '+data.username+' 已开通，绑定门店 '+data.shop_id+'。');await loadAdmin()})}
async function saveShop(){await run(async()=>{const body=Object.fromEntries(['name','branch','address','district','hours','is_open'].map(k=>[k,shop.value[k]]));const data=await call('/merchant/shops/'+shop.value.id,{method:'PATCH',body});emit('notice',data.cache==='invalidated'?'门店资料已保存，详情缓存已删除。':'门店资料已保存；缓存删除待后台重试，用户可能暂时看到旧资料。任务 '+data.cache_task.id);await loadCacheTasks()})}
async function createCoupon(){await run(async()=>{const body={...coupon.value,quantity:Number(coupon.value.quantity)};for(const k of ['starts_at','ends_at','use_starts_at','use_ends_at'])body[k]=new Date(body[k]).toISOString();const data=await call('/merchant/coupons',{method:'POST',body});couponPage.value=1;await loadCoupons();emit('notice','券 #'+data.id+' 已保存为草稿，请点击发布后再领取。')})}
async function publication(c,action){await run(async()=>{await call('/merchant/coupons/'+c.id+'/'+action,{method:'POST'});await loadCoupons();emit('notice',action==='publish'?'优惠券已发布。':'已停止发放；已领取且在使用期内的券仍可核销。')})}
async function redeem(){await run(async()=>{lastRedeemed.value=await call('/merchant/redeem',{method:'POST',body:{code:code.value.trim()}});code.value='';await loadRecords();emit('notice','核销成功，订单 #'+lastRedeemed.value.id+' 已记录操作人和时间。')})}
function date(value){return new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}
function state(value){return {draft:'草稿',published:'已发布',withdrawn:'已下架',claimed:'待使用',upcoming:'未到使用时间',redeemed:'已核销',expired:'已过期'}[value]||value}
onMounted(()=>{run(props.mode==='manage'?loadAdmin:loadMerchant);if(props.mode==='merchant')pendingTimer=setInterval(()=>{if(!busy.value)loadPending()},5000)})
onUnmounted(()=>{disposed=true;clearInterval(pendingTimer)})
</script>
<template>
<section class="page-content workspace" :aria-busy="busy">
  <template v-if="mode==='manage'">
    <p class="eyebrow">CITYLIVE ADMINISTRATION</p><h1>管理后台<span class="branddot">.</span></h1>
    <p class="muted">先准备门店，再开通商家账号。普通注册无法选择商家或管理员身份。</p>
    <div class="workspace-grid">
      <form class="panel form-grid" @submit.prevent="createShop" data-testid="admin-shop-form">
        <h2>创建门店</h2>
        <label>商家名称<input v-model="newShop.name" aria-label="新门店名称" required maxlength="100"></label>
        <label>分店名称<input v-model="newShop.branch" aria-label="新分店名称" required maxlength="100"></label>
        <label>地址<input v-model="newShop.address" aria-label="新门店地址" required maxlength="200"></label>
        <label>区域<input v-model="newShop.district" aria-label="新门店区域" required maxlength="50"></label>
        <label>营业时间<input v-model="newShop.hours" required maxlength="100"></label>
        <button :disabled="busy">创建门店</button>
      </form>
      <form class="panel form-grid" @submit.prevent="createMerchant" data-testid="admin-merchant-form">
        <h2>开通商家账号</h2>
        <label>商家账号<input aria-label="商家账号" v-model="merchant.username" required minlength="3" maxlength="50" pattern="[a-z0-9_]+" autocomplete="off"></label>
        <label>初始密码<input aria-label="商家初始密码" v-model="merchant.password" type="password" required minlength="10" maxlength="128" autocomplete="new-password"></label>
        <label>绑定门店编号<input aria-label="绑定门店编号" v-model="merchant.shop_id" type="number" min="1" required list="shop-options"><datalist id="shop-options"><option v-for="s in shops" :value="s.id" :key="s.id">{{s.name}} · {{s.branch}}</option></datalist></label>
        <p class="muted">密码至少 10 字符。商家只能管理绑定门店，账号名创建后不能与普通用户重名。</p>
        <button :disabled="busy">开通商家</button>
      </form>
    </div>
    <h2>已开通商家</h2><button class="outline" :disabled="busy" @click="run(loadAdmin)">刷新商家</button>
    <article class="order-row" v-for="m in merchants" :key="m.id"><strong>{{m.username}}</strong><span>绑定门店 {{m.shop_id}} · 用户 #{{m.id}}</span></article>
  </template>
  <template v-else-if="shop">
    <p class="eyebrow">MERCHANT WORKSPACE · NO. {{shop.id}}</p><h1>商家后台<span class="branddot">.</span></h1>
    <p class="muted">{{shop.name}} · {{shop.branch}}。操作权限由服务端根据当前登录身份检查。</p>
    <section class="panel" data-testid="pending-redemptions">
      <div class="section-heading"><h2>待核销（{{pendingTotal}}）</h2><button class="outline" :disabled="busy" @click="loadPending">刷新待核销</button></div>
      <p class="muted">顾客到店后在本人券包申请，店员核对本人及订单后确认。每 5 秒自动刷新，仅显示本门店尚可确认的申请。</p>
      <p v-if="newRequestIds.size" class="new-redemption-notice" role="status">本店有 {{newRequestIds.size}} 条新核销申请</p>
      <p v-if="pendingError" role="alert">待核销刷新失败：{{pendingError}}</p>
      <p v-else-if="!pending.length" class="muted">暂无待核销申请。</p>
      <article class="order-row" :class="{'new-redemption':newRequestIds.has(o.id)}" v-for="o in pending" :key="o.id" :data-testid="'pending-order-'+o.id">
        <div><h3>订单 #{{o.id}} · 优惠券 #{{o.coupon_id}} <span v-if="newRequestIds.has(o.id)" class="new-redemption-label">新申请</span></h3><p>顾客账号 #{{o.user_id}} · 门店 {{o.shop_id}}</p><small>申请 {{date(o.redemption_requested_at)}} · 最晚确认 <time :datetime="o.redemption_confirm_by">{{date(o.redemption_confirm_by)}}</time></small></div>
        <button :disabled="busy" @click="confirmPending(o)">确认核销</button>
      </article>
      <div class="pagination" v-if="pendingTotal>10"><button :disabled="busy||pendingPage===1" @click="pendingPage--;loadPending()">上一页</button><span>{{pendingPage}}</span><button :disabled="busy||pendingPage*10>=pendingTotal" @click="pendingPage++;loadPending()">下一页</button></div>
    </section>
    <div class="workspace-grid">
      <form class="panel form-grid" @submit.prevent="saveShop" data-testid="merchant-shop-form">
        <h2>门店资料</h2>
        <label>名称<input v-model="shop.name" aria-label="门店名称" required maxlength="100"></label>
        <label>分店<input v-model="shop.branch" aria-label="分店名称" required maxlength="100"></label>
        <label>地址<input v-model="shop.address" aria-label="门店地址" required maxlength="200"></label>
        <label>区域<input v-model="shop.district" required maxlength="50"></label>
        <label>营业时间<input v-model="shop.hours" required maxlength="100"></label>
        <label class="checkbox"><input type="checkbox" v-model="shop.is_open">正在营业</label>
        <button :disabled="busy">保存门店资料</button>
      </form>
      <form class="panel form-grid" @submit.prevent="createCoupon" data-testid="merchant-coupon-form">
        <h2>新建限量券</h2>
        <label>券名称<input aria-label="券名称" v-model="coupon.title" required maxlength="150"></label>
        <label>发放总量<input aria-label="发放总量" v-model="coupon.quantity" type="number" min="1" max="100000" required></label>
        <label>领取开始<input aria-label="领取开始" v-model="coupon.starts_at" type="datetime-local" required></label>
        <label>领取截止<input aria-label="领取截止" v-model="coupon.ends_at" type="datetime-local" required></label>
        <label>使用开始<input aria-label="使用开始" v-model="coupon.use_starts_at" type="datetime-local" required></label>
        <label>使用截止<input aria-label="使用截止" v-model="coupon.use_ends_at" type="datetime-local" required></label>
        <small class="muted">时间按本机时区输入，保存为 UTC。创建后需发布；发放量与使用期创建后固定。</small>
        <button :disabled="busy">保存券草稿</button>
      </form>
    </div>
    <div class="section-heading"><h2>门店缓存刷新</h2><button class="outline" :disabled="busy" @click="run(loadCacheTasks)">刷新缓存任务</button></div>
    <p v-if="!cacheTasks.length" class="muted">暂无缓存删除任务。</p>
    <article class="order-row" v-for="t in cacheTasks" :key="t.id" :data-testid="'cache-task-'+t.id"><div><strong>{{t.state==='completed'?'已完成':'等待重试'}} · 尝试 {{t.attempts}} 次</strong><p>任务 {{t.id}}</p><small>最近错误：{{t.last_error||'无'}} · {{t.completed_at?'完成 '+date(t.completed_at):'下次尝试 '+date(t.next_attempt_at)}}</small></div></article>
    <div class="section-heading"><h2>本店优惠券</h2><button class="outline" :disabled="busy" @click="run(loadCoupons)">刷新本店券</button></div>
    <article class="order-row" v-for="c in coupons" :key="c.id" :data-testid="'merchant-coupon-'+c.id">
      <div><h3>#{{c.id}} {{c.title}}</h3><p>{{state(c.publication_status)}} · 剩余 {{c.stock}} / {{c.total_quantity}} 张</p><small>领取 {{date(c.starts_at)}} 至 {{date(c.ends_at)}}<br>使用 {{date(c.use_starts_at)}} 至 {{date(c.use_ends_at)}}</small></div>
      <button v-if="c.publication_status!=='published'" :disabled="busy" @click="publication(c,'publish')">发布</button>
      <button v-else class="outline" :disabled="busy" @click="publication(c,'withdraw')">下架</button>
    </article>
    <div class="pagination" v-if="couponTotal>10"><button :disabled="busy||couponPage===1" @click="couponPage--;run(loadCoupons)">上一页</button><span>{{couponPage}}</span><button :disabled="busy||couponPage*10>=couponTotal" @click="couponPage++;run(loadCoupons)">下一页</button></div>
    <form class="panel form-grid" @submit.prevent="redeem" data-testid="merchant-redeem-form">
      <h2>凭证核销（备用入口）</h2><p class="muted">优先使用上方待核销列表。也可由用户出示本人券包中的完整凭证，仅核销本门店且在使用有效期内的券。</p>
      <label>核销凭证<textarea aria-label="核销凭证" v-model="code" required maxlength="150" autocomplete="off" spellcheck="false"></textarea></label>
      <button :disabled="busy">确认核销</button>
      <p v-if="lastRedeemed" role="status">订单 #{{lastRedeemed.id}} 已核销 · {{date(lastRedeemed.redeemed_at)}} · 操作人 #{{lastRedeemed.redeemed_by}}</p>
    </form>
    <div class="section-heading"><h2>本店领取与核销记录</h2><button class="outline" :disabled="busy" @click="run(loadRecords)">刷新记录</button></div>
    <p v-if="!records.length" class="empty">还没有领取记录。</p>
    <article class="order-row" v-for="o in records" :key="o.id" :data-testid="'merchant-order-'+o.id"><div><h3>订单 #{{o.id}} · 优惠券 #{{o.coupon_id}}</h3><p>领取人 #{{o.user_id}} · {{state(o.status)}}</p><small>使用至 {{date(o.valid_until)}}<template v-if="o.redeemed_at"> · {{date(o.redeemed_at)}} 核销 · 操作人 #{{o.redeemed_by}}</template></small></div></article>
    <div class="pagination" v-if="recordTotal>10"><button :disabled="busy||recordPage===1" @click="recordPage--;run(loadRecords)">上一页</button><span>{{recordPage}}</span><button :disabled="busy||recordPage*10>=recordTotal" @click="recordPage++;run(loadRecords)">下一页</button></div>
  </template>
  <p v-else class="muted">正在加载后台数据…</p>
</section>
</template>

<style scoped>
.new-redemption {
  background: #f2f7e8;
  border-color: #819c5c;
}
.new-redemption-notice, .new-redemption-label {
  color: #304d23;
  font-weight: 700;
}
.new-redemption-label {
  margin-inline-start: 0.5rem;
  font-size: 0.75rem;
}
</style>
