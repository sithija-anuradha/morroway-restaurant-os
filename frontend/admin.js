const $=s=>document.querySelector(s), fmt=n=>"$"+Number(n||0).toFixed(2);
const statuses=["new","accepted","preparing","ready_for_pickup","ready_for_delivery","out_for_delivery","completed","cancelled"];
async function api(url,options={}){const r=await fetch(url,{...options,headers:{"Content-Type":"application/json",...(options.headers||{})}});if(r.status===401){location.href="/admin/login";throw new Error("Session expired.");}const d=await r.json();if(!r.ok)throw new Error(d.detail||"Request failed.");return d;}
function toast(s){const t=$("#adminToast");t.textContent=s;t.classList.add("show");setTimeout(()=>t.classList.remove("show"),2200)}
async function loadDashboard(){
  const [me,dash,orders,menu]=await Promise.all([api("/api/admin/me"),api("/api/admin/dashboard"),api("/api/admin/orders"),api("/api/admin/menu")]);
  $("#adminEmail").textContent=me.email;$("#todayOrders").textContent=dash.today_orders;$("#last28Orders").textContent=dash.last_28_days_orders;
  $("#todayRevenue").textContent=fmt(dash.today_revenue);$("#previousRevenue").textContent=fmt(dash.previous_month_revenue);
  $("#lastUpdated").textContent="Updated "+new Date().toLocaleTimeString();
  renderOrders(orders);renderMenu(menu);
}
function renderOrders(orders){
  $("#ordersBody").innerHTML=orders.length?orders.map(o=>`<tr><td><strong>${o.order_number}</strong><span class="sub-cell">${new Date(o.created_at).toLocaleString()}</span></td><td>${esc(o.customer_name)}<span class="sub-cell">${esc(o.phone)}</span></td><td>${o.order_type.toUpperCase()}<span class="sub-cell">${o.items.map(i=>`${i.quantity}× ${esc(i.name)}`).join(", ")}</span></td><td><strong>${fmt(o.total)}</strong></td><td><span class="status-pill">${o.status.replaceAll("_"," ")}</span></td><td><select class="status-select" data-status="${o.id}">${statuses.map(s=>`<option value="${s}" ${s===o.status?"selected":""}>${s.replaceAll("_"," ")}</option>`).join("")}</select></td></tr>`).join(""):'<tr><td colspan="6" class="empty">No orders yet. New customer orders will appear here.</td></tr>';
  document.querySelectorAll("[data-status]").forEach(s=>s.addEventListener("change",async()=>{try{await api(`/api/admin/orders/${s.dataset.status}/status`,{method:"PATCH",body:JSON.stringify({status:s.value})});toast("Order status updated.");}catch(e){toast(e.message);loadDashboard();}}));
}
function renderMenu(items){
  $("#menuBody").innerHTML=items.map(x=>`<tr><td><strong>${esc(x.name)}</strong><span class="sub-cell">${esc(x.description)}</span></td><td>${esc(x.category)}</td><td>${fmt(x.price)}</td><td>${x.available?"Available":"Hidden"}</td><td><button class="action-button" data-toggle="${x.id}">${x.available?"Hide item":"Make available"}</button></td></tr>`).join("");
  document.querySelectorAll("[data-toggle]").forEach(b=>b.addEventListener("click",async()=>{try{await api(`/api/admin/menu/${b.dataset.toggle}/availability`,{method:"PATCH"});toast("Menu availability updated.");loadDashboard();}catch(e){toast(e.message);}}));
}
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
$("#refreshButton").addEventListener("click",()=>loadDashboard().catch(e=>toast(e.message)));
$("#logoutButton").addEventListener("click",async()=>{await api("/api/admin/logout",{method:"POST"});location.href="/admin/login";});
loadDashboard().catch(e=>toast(e.message));setInterval(()=>loadDashboard().catch(()=>{}),30000);
