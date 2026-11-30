const $ = (s) => document.querySelector(s);
let menu = [], cart = {}, activeCategory = "All";
const money = n => "$" + Number(n || 0).toFixed(2);

async function loadMenu(){
  try{
    const res = await fetch("/api/menu");
    if(!res.ok) throw new Error("Menu could not be loaded.");
    menu = await res.json();
    renderCategories(); renderMenu();
  }catch(e){ $("#menuGrid").innerHTML = `<p class="muted">${e.message} Please refresh.</p>`; }
}
function renderCategories(){
  const categories = ["All", ...new Set(menu.map(x=>x.category))];
  $("#categoryTabs").innerHTML = categories.map(c=>`<button class="category-tab ${c===activeCategory?"active":""}" data-category="${escapeHtml(c)}">${escapeHtml(c)}</button>`).join("");
  document.querySelectorAll(".category-tab").forEach(b=>b.addEventListener("click",()=>{activeCategory=b.dataset.category;renderCategories();renderMenu()}));
}
function renderMenu(){
  const list = menu.filter(x=>activeCategory==="All"||x.category===activeCategory);
  $("#menuGrid").innerHTML = list.map(x=>`<article class="menu-card"><div class="food-image"><img src="${escapeAttr(x.image_url)}" alt="${escapeAttr(x.name)}" loading="lazy">${x.featured?'<span class="featured-tag">HOUSE FAVOURITE</span>':""}</div><div class="menu-info"><div class="menu-meta"><h3>${escapeHtml(x.name)}</h3><span class="price">${money(x.price)}</span></div><p>${escapeHtml(x.description)}</p><button class="add-button" data-add="${x.id}">＋ Add to your order</button></div></article>`).join("");
  document.querySelectorAll("[data-add]").forEach(b=>b.addEventListener("click",()=>addToCart(Number(b.dataset.add))));
}
function escapeHtml(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function escapeAttr(v){return escapeHtml(v);}
function addToCart(id){cart[id]=(cart[id]||0)+1;renderCart();toast("Added to your order.");}
function changeQty(id,delta){cart[id]=(cart[id]||0)+delta;if(cart[id]<=0)delete cart[id];renderCart();}
function cartItems(){return Object.entries(cart).map(([id,qty])=>({item:menu.find(x=>x.id===Number(id)),qty})).filter(x=>x.item);}
function renderCart(){
  const rows=cartItems();const count=rows.reduce((s,x)=>s+x.qty,0);const subtotal=rows.reduce((s,x)=>s+x.item.price*x.qty,0);
  $("#cartCount").textContent=count;$("#subtotal").textContent=money(subtotal);$("#grandTotal").textContent=money(subtotal);$("#deliveryFee").textContent="Calculated at checkout";
  $("#cartLines").innerHTML=rows.length?rows.map(({item,qty})=>`<div class="cart-row"><div><strong>${escapeHtml(item.name)}</strong><small>${money(item.price)} each</small></div><div class="qty-controls"><button data-qty="${item.id}" data-delta="-1">−</button><span>${qty}</span><button data-qty="${item.id}" data-delta="1">+</button></div></div>`).join(""):'<p class="muted">Your table is waiting. Add something delicious.</p>';
  document.querySelectorAll("[data-qty]").forEach(b=>b.addEventListener("click",()=>changeQty(Number(b.dataset.qty),Number(b.dataset.delta))));
}
function openCart(){ $("#scrim").classList.add("show");$("#cartDrawer").classList.add("open");}
function closeCart(){ $("#scrim").classList.remove("show");$("#cartDrawer").classList.remove("open");}
function toast(msg){const el=$("#toast");el.textContent=msg;el.classList.add("show");setTimeout(()=>el.classList.remove("show"),2100);}
$("#openCart").addEventListener("click",openCart);$("#closeCart").addEventListener("click",closeCart);$("#scrim").addEventListener("click",closeCart);
$("#checkoutButton").addEventListener("click",()=>{if(!cartItems().length){toast("Add an item before checkout.");return;}closeCart();$("#checkoutModal").classList.add("show");});
$("#closeCheckout").addEventListener("click",()=>$("#checkoutModal").classList.remove("show"));
$("#orderType").addEventListener("change",e=>{$(".address-field").classList.toggle("hidden",e.target.value!=="delivery");});
$("#checkoutForm").addEventListener("submit",async e=>{
  e.preventDefault();$("#checkoutError").textContent="";
  const form=new FormData(e.currentTarget);const payload=Object.fromEntries(form.entries());
  payload.items=cartItems().map(x=>({menu_item_id:x.item.id,quantity:x.qty}));
  if(payload.order_type==="pickup")payload.address=null;
  const submit=e.currentTarget.querySelector("button[type=submit]");submit.disabled=true;submit.textContent="Placing your order…";
  try{
    const res=await fetch("/api/orders",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
    const data=await res.json();if(!res.ok)throw new Error(data.detail||"Could not place order.");
    cart={};renderCart();$("#checkoutModal").classList.remove("show");e.currentTarget.reset();$(".address-field").classList.add("hidden");
    toast(`Order ${data.order_number} received · ${money(data.total)}`);
  }catch(err){$("#checkoutError").textContent=err.message;}
  finally{submit.disabled=false;submit.innerHTML='Place my order <span>↗</span>';}
});
loadMenu();renderCart();
