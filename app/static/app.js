const $=s=>document.querySelector(s), esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let state={items:[],authors:[],queue:[],download_dir:"",parallelism:3,sync:{status:"idle"},account:null,mode:"real",page:"authors",filter:"Все",authorFilter:"all",search:"",authorSearch:"",selected:new Set(),selectedTags:new Set(),tagSearch:"",tagSort:"count",sort:"old",statusFilter:"all",pageNum:1,quality:"best",busy:false};
const demo=()=>state.mode==="demo";
async function api(url,body){let r=await fetch(url,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});let d;try{d=await r.json()}catch{throw Error("Некорректный ответ локального сервера.")}if(!r.ok)throw Error(d.error||"Ошибка "+r.status);return d}
async function refresh(){Object.assign(state,await api("/api/state?mode="+state.mode));$("#queueBadge").textContent=state.queue.filter(q=>q.status!=="done").length;$("#folderShort").textContent=state.download_dir.split(/[\\/]/).filter(Boolean).slice(-2).join("\\");$("#profileName").textContent=state.account?.name||"Не подключён";$("#profileStatus").textContent=state.account?"Аккаунт Boosty подключён":"Аккаунт Boosty";$("#modeBadge").textContent=demo()?"ДЕМО":"BOOSTY";render()}
function toast(t){let x=$("#toast");x.textContent=t;x.style.display="block";clearTimeout(toast.timer);toast.timer=setTimeout(()=>x.style.display="none",4500)}
async function action(label,fn){if(state.busy)return;state.busy=true;render();toast(label);try{await fn();await refresh()}catch(e){toast(e.message)}finally{state.busy=false;render()}}
function head(title,sub,extra=""){return `<div class="pagehead"><div><h1>${title}</h1><div class="sub">${sub}</div></div><div class="head-actions">${extra}</div></div>`}
const busy=()=>state.busy?'disabled':'';
function stats(){return `<div class="stats">${[["Авторы",state.authors.length],["Публикации",state.items.length],["В библиотеке",state.items.filter(x=>x.downloaded).length],["В очереди",state.queue.filter(q=>q.status!=="done").length]].map(([k,v])=>`<div class="stat"><label>${k}</label><strong>${v}</strong></div>`).join("")}</div>`}
function authorFace(a){return `<div class="authoricon">${a.avatar_url?`<img alt="" loading="lazy" referrerpolicy="no-referrer" src="${esc(a.avatar_url)}" onerror="this.remove()">`:""}<span>${esc((a.name||"?").slice(0,1).toUpperCase())}</span></div>`}
function authorCards(){
 const filtered=state.authors.filter(a=>`${a.name} ${a.handle}`.toLowerCase().includes(state.authorSearch.toLowerCase()));
 if(!filtered.length)return `<div class="empty-state"><div class="empty-icon">◎</div><h3>${state.authors.length?"Авторы не найдены":"Добавьте первого автора"}</h3><p>${state.authors.length?"Измените поисковый запрос.":"Подключите аккаунт и импортируйте подписки или вставьте ссылку на блог."}</p></div>`;
 return `<div class="authors-grid">${filtered.map(a=>`<article class="author-tile"><div class="author-banner">${a.cover_url?`<img src="${esc(a.cover_url)}" alt="" referrerpolicy="no-referrer" loading="lazy">`:""}</div><div class="author-inner">${authorFace(a)}<div class="author-info"><h3>${esc(a.name)}</h3><div class="muted">${esc(a.handle)}</div><div class="author-meta"><span class="pill">${a.origin==="subscription"?"Подписка":a.origin==="demo"?"Демо":"Добавлен вручную"}</span>${a.level?`<span class="muted">${esc(a.level)}</span>`:""}</div></div><div class="author-footer"><span class="muted">${a.post_count} публикаций в каталоге</span><button class="btn" data-author="${a.id}" ${busy()}>Материалы →</button></div>${a.slug?`<div class="author-footer secondary-row"><a href="https://boosty.to/${encodeURIComponent(a.slug)}" target="_blank" rel="noopener noreferrer">Открыть Boosty ↗</a><button class="btn ghost" data-posts="${a.id}" ${busy()}>↻ Подгрузить</button></div>`:""}</div></article>`).join("")}</div>`;
}
function authPanel(){return `<div class="connect-panel"><div class="connect-icon">${state.account?"✓":"⇄"}</div><div class="connect-copy"><h3>${state.account?`Подключён: ${esc(state.account.name)}`:"Подключите аккаунт Boosty"}</h3><p>${state.account?"Авторы и каталоги обновляются автоматически после подключения.":"Используйте auth_token из вашего config.json. Токен хранится только до закрытия приложения."}</p></div><div class="head-actions">${state.account?`<button class="btn" id="disconnect" ${busy()}>Отключить</button><button class="btn primary" id="syncAll" ${state.busy||activeSync()?"disabled":""}>↻ Обновить всё</button>`:`<button class="btn primary" id="connect" ${busy()}>Подключить аккаунт</button>`}</div></div>`}
function activeSync(){return ["queued","running"].includes(state.sync?.status)}
function syncMarkup(){let x=state.sync||{};if(x.status==="idle")return "";let progress=x.total?Math.round(x.completed*100/x.total):0;return `<div class="sync-banner ${activeSync()?"running":""}"><div class="sync-copy"><b>${activeSync()?"↻ Автоматическая синхронизация":x.status==="done"?"✓ Каталоги обновлены":x.status==="error"?"Синхронизация остановлена":"Синхронизация завершена"}</b><span>${esc(x.message||"")}${x.current?" · "+esc(x.current):""}</span><span class="muted">${x.total?`${x.completed}/${x.total} авторов · `:""}${x.posts||0} публикаций${x.errors?" · ошибок: "+x.errors:""}</span>${activeSync()?`<div class="progress"><span style="width:${progress}%"></span></div>`:""}</div>${activeSync()?'<button class="btn" id="syncStop">Остановить</button>':state.account?'<button class="btn ghost" id="syncAllBanner">Обновить снова</button>':""}</div>`}
const collator=new Intl.Collator("ru",{numeric:true,sensitivity:"base"});
const tagsOf=x=>x.tags?.length?x.tags:[{key:"__untagged__",title:"Без тега"}];
function baseItems(){return state.items.filter(x=>(state.filter==="Все"||x.kind===state.filter)&&(state.authorFilter==="all"||String(x.author_id)===state.authorFilter)&&(state.page!=="library"||x.downloaded))}
function job(x){return state.queue.find(q=>q.item_id===x.id)}
function eligible(x){let q=job(x);return !x.downloaded&&(demo()||x.kind==="Видео"&&x.available)&&(!q||q.status==="done")}
function filtered(){
 let items=baseItems().filter(x=>(!state.selectedTags.size||tagsOf(x).some(t=>state.selectedTags.has(t.key)))&&
   [x.title,x.author_name,...tagsOf(x).map(t=>t.title)].join(" ").toLowerCase().includes(state.search.toLowerCase())&&
   (state.statusFilter==="all"||state.statusFilter==="new"&&!x.downloaded||state.statusFilter==="done"&&x.downloaded||state.statusFilter==="queue"&&job(x)&&job(x).status!=="done"));
 return items.sort((a,b)=>state.sort==="downloadOld"?(a.downloaded_at||0)-(b.downloaded_at||0)||a.published.localeCompare(b.published)||collator.compare(a.title,b.title):state.sort==="downloadNew"?(b.downloaded_at||0)-(a.downloaded_at||0)||b.published.localeCompare(a.published):state.sort==="old"?a.published.localeCompare(b.published)||collator.compare(a.title,b.title):state.sort==="title"?collator.compare(a.title,b.title):state.sort==="tag"?collator.compare(tagsOf(a)[0].title,tagsOf(b)[0].title)||a.published.localeCompare(b.published)||collator.compare(a.title,b.title):b.published.localeCompare(a.published)||b.id-a.id);
}
function availableTags(){
 let tags=new Map();
 for(let x of baseItems())for(let t of tagsOf(x)){let v=tags.get(t.key);if(v){v.count++;if(eligible(x))v.ready++}else tags.set(t.key,{...t,count:1,ready:eligible(x)?1:0})}
 return [...tags.values()].sort((a,b)=>state.tagSort==="name"?collator.compare(a.title,b.title):b.count-a.count||collator.compare(a.title,b.title));
}
const pageSize=48;
function visible(){return filtered()}
function resetSelection(){state.selected.clear();state.pageNum=1}
function toolbar(){return `<div class="toolbar"><input class="field search" id="search" placeholder="Поиск по названию или тегу…" value="${esc(state.search)}"><select class="field" id="authorFilter"><option value="all">Все авторы</option>${state.authors.map(a=>`<option value="${a.id}" ${state.authorFilter===String(a.id)?"selected":""}>${esc(a.name)}</option>`).join("")}</select><select class="field" id="kindFilter">${["Все","Видео","Фото","Аудио","Файл","Архив","Пост"].map(t=>`<option ${state.filter===t?"selected":""}>${t}</option>`).join("")}</select></div><div class="toolbar compact-toolbar"><label>Сортировка <select class="field" id="sortFilter">${[["old","Публикации: старые → новые"],["new","Публикации: новые → старые"],["downloadOld","Скачанные: старые → новые"],["downloadNew","Скачанные: новые → старые"],["tag","По тегу, затем по дате"],["title","По названию / номеру"]].map(([v,n])=>`<option value="${v}" ${state.sort===v?"selected":""}>${n}</option>`).join("")}</select></label><label>Статус <select class="field" id="statusFilter">${[["all","Все"],["new","Не скачано"],["done","Скачано"],["queue","В очереди"]].map(([v,n])=>`<option value="${v}" ${state.statusFilter===v?"selected":""}>${n}</option>`).join("")}</select></label></div>`}
function tagPanel(){
 const all=availableTags(), shown=all.filter(t=>t.title.toLowerCase().includes(state.tagSearch.toLowerCase()));
 return `<section class="tag-panel"><div class="tag-panel-head"><div><h3>Теги и серии</h3><span class="muted">${all.length} тегов · выбирайте несколько</span></div><button class="btn ghost" id="clearTags" ${state.selectedTags.size?"":"disabled"}>Сбросить (${state.selectedTags.size})</button></div><div class="toolbar tag-search"><input class="field search" id="tagSearch" placeholder="Найти тег…" value="${esc(state.tagSearch)}"><select class="field" id="tagSort"><option value="count" ${state.tagSort==="count"?"selected":""}>По количеству</option><option value="name" ${state.tagSort==="name"?"selected":""}>По алфавиту</option></select></div><div class="tag-list" id="tagList">${shown.length?shown.map(t=>`<label class="tag-option ${state.selectedTags.has(t.key)?"chosen":""}"><input type="checkbox" data-tag="${esc(t.key)}" ${state.selectedTags.has(t.key)?"checked":""}><span title="${esc(t.title)}">${esc(t.title)}</span><b title="Публикаций с тегом">${t.count}</b></label>`).join(""):'<div class="muted">Теги не найдены.</div>'}</div>${state.selectedTags.size?`<div class="chosen-tags">${[...state.selectedTags].map(k=>`<button class="tag-chip active" data-tag-chip="${esc(k)}">${esc(all.find(t=>t.key===k)?.title||k)} <span>×</span></button>`).join("")}</div>`:""}</section>`;
}
function batchBar(list){let ready=list.filter(eligible);let chosen=ready.filter(x=>state.selected.has(x.id));return `<div class="batch-bar"><div class="batch-copy"><b>${list.length} публикаций</b><span>${ready.length} можно добавить · ${chosen.length} выбрано</span></div><div class="head-actions"><button class="btn ghost" id="clearSelected" ${chosen.length?"":"disabled"}>Снять выбор</button><button class="btn" id="selectAll" ${ready.length?"":"disabled"}>Выбрать все (${ready.length})</button><button class="btn" id="bulk" ${chosen.length?"":"disabled"}>↓ Выбранное (${chosen.length})</button><button class="btn primary" id="bulkFiltered" ${ready.length?"":"disabled"}>↓ Всё по фильтру (${ready.length})</button></div></div><div class="folder-hint"><span class="muted">Сохранение: <strong>${esc(state.download_dir)}</strong></span><button class="textbtn" id="folderBtn2">Выбрать папку →</button></div>`}
function paginated(list){let count=Math.max(1,Math.ceil(list.length/pageSize));state.pageNum=Math.min(state.pageNum,count);return cards(list.slice((state.pageNum-1)*pageSize,state.pageNum*pageSize))+`<div class="pagination"><button class="btn" id="prevPage" ${state.pageNum>1?"":"disabled"}>← Назад</button><span class="muted">${state.pageNum} / ${count} · ${list.length} публикаций</span><button class="btn" id="nextPage" ${state.pageNum<count?"":"disabled"}>Далее →</button></div>`}
function postUrl(x){return x.slug&&x.source_id?`https://boosty.to/${encodeURIComponent(x.slug)}/posts/${encodeURIComponent(x.source_id.split(":").pop())}`:""}
function cardStatus(x){if(x.downloaded)return "✓ Скачано";let q=job(x);return q&&q.status!=="done"?statusName(q.status):x.available?"Доступно":"Нет доступа"}
function cards(items){if(!items.length)return `<div class="empty-state"><h3>Материалы не найдены</h3><p>Попробуйте изменить фильтры.</p></div>`;return `<div class="cards">${items.map(x=>`<article class="card ${state.selected.has(x.id)?"selected-card":""}"><div class="thumb">${esc(x.emoji)}<span class="pill kind">${esc(x.kind)}</span>${eligible(x)?`<input type="checkbox" data-select="${x.id}" ${state.selected.has(x.id)?"checked":""} aria-label="Выбрать публикацию">`:""}</div><div class="cardbody"><h3>${esc(x.title)}</h3><div class="meta">${esc(x.author_name)} · ${esc(x.published)}${state.page==="library"&&x.downloaded_at?" · сохранено "+new Date(x.downloaded_at*1000).toLocaleDateString("ru-RU"):""}</div><div class="card-tags">${tagsOf(x).map(t=>`<button class="tag-chip ${state.selectedTags.has(t.key)?"active":""}" data-tag-chip="${esc(t.key)}" title="Фильтр по тегу">${esc(t.title)}</button>`).join("")}</div><div class="cardfoot"><span class="pill ${x.downloaded?"success-pill":""}">${cardStatus(x)}</span></div><div class="actions"><button class="btn" data-preview="${x.id}">${x.downloaded&&!demo()?"Смотреть":"Подробнее"}</button>${eligible(x)?`<button class="btn primary" data-add="${x.id}">↓ Скачать</button>`:postUrl(x)?`<a class="btn" href="${esc(postUrl(x))}" target="_blank" rel="noopener noreferrer">Boosty ↗</a>`:""}</div></div></article>`).join("")}</div>`}
const statusName=s=>({queued:"В очереди",downloading:"Загрузка",paused:"На паузе",error:"Ошибка",done:"Готово"}[s]||s);
function size(n){if(!n)return "0 Б";let i=Math.min(3,Math.floor(Math.log(n)/Math.log(1024)));return (n/1024**i).toFixed(i?1:0)+" "+["Б","КБ","МБ","ГБ"][i]}
function speedSummary(){
 let active=state.queue.filter(q=>q.status==="downloading"),waiting=state.queue.filter(q=>q.status==="queued").length;
 let total=active.reduce((a,q)=>a+(Number(q.speed)||0),0);
 return `<div class="speed-stat"><span>Общая скорость</span><strong>${size(total)}/с</strong></div><div class="speed-stat"><span>Активные загрузки</span><strong>${active.length} / ${state.parallelism}</strong></div><div class="speed-stat"><span>В очереди</span><strong>${waiting}</strong></div>`;
}
function parallelSetting(){
 return `<div class="parallel-setting"><div><b>Одновременные загрузки</b><p class="sub">Скачивание разных видео параллельно. Изменение действует на новые задачи.</p></div><select class="field" id="parallelism" aria-label="Количество одновременных загрузок">${[1,2,3,4].map(n=>`<option value="${n}" ${state.parallelism===n?"selected":""}>${n} видео</option>`).join("")}</select></div>`;
}
function queueRows(){let order={downloading:0,queued:1,paused:2,error:3,done:4};let q=[...state.queue].sort((a,b)=>(order[a.status]??1)-(order[b.status]??1)||a.id-b.id);return q.length?q.map(x=>`<div class="queue-row"><div class="queue-top"><div class="rowmain"><div class="rowtitle">${esc(x.title)}</div><div class="rowmeta">${esc(x.author_name||"")} ${x.dest_tag?"· "+esc(x.dest_tag):""} · ${esc(x.detail||"")}</div></div><span class="queue-status ${esc(x.status)}">${esc(statusName(x.status))}</span></div>${!demo()?`<div class="progress-label"><span>${x.parts_total?`Часть ${x.part_no}/${x.parts_total} · `:""}${size(x.bytes_done)}${x.bytes_total?" / "+size(x.bytes_total):""}${x.speed?" · "+size(x.speed)+"/с":""}</span><b>${x.progress}%</b></div><div class="progress"><span style="width:${Math.max(0,Math.min(100,x.progress))}%"></span></div>`:""}<div class="queue-actions"><span class="muted path-small" title="${esc(x.dest_root||"")}">${x.dest_root?esc(x.dest_root):""}</span>${["queued","downloading"].includes(x.status)?`<button class="btn" data-job="${x.id}" data-action="pause">Пауза</button>`:["paused","error"].includes(x.status)?`<button class="btn" data-job="${x.id}" data-action="resume">${x.status==="error"?"Повторить":"Продолжить"}</button>`:""}<button class="btn ghost" data-job="${x.id}" data-action="remove">Убрать</button></div></div>`).join(""):'<div class="empty">Очередь пуста. Добавьте видео из каталога.</div>'}
function render(){
 let m=$("#main"),p=state.page;
 document.querySelectorAll(".nav").forEach(b=>b.classList.toggle("active",b.dataset.page===p));
 if(p==="authors")m.innerHTML=head("Авторы",demo()?"Демонстрационные авторы":"Управление источниками вашей медиатеки",demo()?"":`<button class="btn" id="addAuthor" ${busy()}>+ Добавить автора</button>`)+(!demo()?authPanel():"")+`<div class="toolbar author-toolbar"><input class="field search" id="authorSearch" value="${esc(state.authorSearch)}" placeholder="Поиск автора или @имени"><span class="muted">${state.authors.length} авторов</span></div>`+authorCards();
 if(p==="home")m.innerHTML=head("Обзор","Ваша локальная медиатека",'<button class="btn primary" data-go="authors">Авторы →</button>')+stats()+(!demo()?authPanel():"")+'<h3 class="sectiontitle">Последние публикации</h3>'+cards(state.items.slice(0,6));
 if(p==="catalog"){let list=visible();m.innerHTML=head("Каталог",demo()?"Демонстрационные публикации":"Доступные публикации · выбор по тегам",!demo()&&state.authorFilter!=="all"?`<button class="btn primary" data-posts="${esc(state.authorFilter)}" ${busy()}>↻ Подгрузить публикации</button>`:"")+toolbar()+tagPanel()+batchBar(list)+paginated(list)}
 if(p==="downloads")m.innerHTML=head("Центр загрузок",demo()?"Демонстрационная очередь":"Параллельные загрузки с сохранением по тегам",demo()?'<button class="btn" data-control="clear">Очистить</button>':'<button class="btn" data-control="pause">Пауза всем</button><button class="btn" data-control="resume">Продолжить все</button><button class="btn ghost" data-control="clear_done">Очистить готовые</button>')+(!demo()&&!state.account?'<div class="notice">Подключите аккаунт Boosty, чтобы очередь начала работать. <button class="btn" id="connect">Подключить</button></div>':"")+(!demo()?`<section class="panel speed-panel"><div class="speed-stats" id="speedStats">${speedSummary()}</div>${parallelSetting()}</section>`:"")+`<div class="panel" id="queueList">${queueRows()}</div>`;
 if(p==="library")m.innerHTML=head("Медиатека",demo()?"Демонстрационные записи":"Скачанные видео · просмотр и папки")+ `<div class="folder-hint"><span class="muted">${esc(state.download_dir)}</span><button class="btn" id="folderBtn2">Выбрать папку</button></div>`+toolbar()+tagPanel()+paginated(visible());
 if(p==="categories")m.innerHTML=head("Категории","Публикации по типу")+ `<div class="cards">${["Видео","Фото","Аудио","Файл","Архив","Пост"].map(k=>`<button class="panel categorybutton" data-kind="${k}"><b>${k}</b><small class="muted">${state.items.filter(x=>x.kind===k).length} публикаций</small></button>`).join("")}</div>`;
 if(p==="settings")m.innerHTML=head("Настройки","Подключение и хранение")+authPanel()+`<section class="panel">${parallelSetting()}</section><section class="panel"><b>Место сохранения</b><p class="sub">${esc(state.download_dir)}</p><button class="btn" id="folderBtn2">Выбрать папку</button> <button class="btn ghost" id="manualFolder">Ввести путь</button></section><section class="panel"><b>Источник каталога</b><p class="sub">Демонстрационные записи хранятся отдельно от реальных авторов.</p><div class="toolbar"><button class="btn ${!demo()?"primary":""}" data-mode="real">Реальные данные</button><button class="btn ${demo()?"primary":""}" data-mode="demo">Демо-режим</button></div><div class="notice">Версия 0.4: 1–4 параллельные загрузки, фильтры по тегам, хранение по папкам и локальный видеоплеер.</div></section>`;
 let heading=m.querySelector(".pagehead");if(heading)heading.insertAdjacentHTML("afterend",`<div id="syncPanel">${syncMarkup()}</div>`);
 bind();
}
function modal(title,content){$("#modalRoot").innerHTML=`<div class="modalback" id="backdrop"><div class="modal"><div class="modalhead"><b>${title}</b><button class="btn" id="closeModal" aria-label="Закрыть">✕</button></div>${content}<div id="modalError" class="modalerror" role="alert"></div></div></div>`;$("#closeModal").onclick=closeModal;$("#backdrop").onclick=e=>{if(e.target.id==="backdrop")closeModal()}}
function closeModal(){$("#modalRoot").innerHTML=""}
function connectModal(){
 modal("Подключение Boosty",`<p>Вставьте access token (auth_token) из вашего существующего config.json или выберите этот файл.</p><form id="tokenForm"><label for="token" class="muted">Access token</label><input id="token" class="field full" type="password" autocomplete="off" placeholder="auth_token" required><label class="file-label">Выбрать config.json / cookies.json<input type="file" id="configFile" accept=".json,application/json"></label><p>Только токен отправляется локальному серверу и затем в API Boosty. Он не сохраняется в базе данных или журнале.</p><button class="btn primary full" type="submit">Проверить и подключить</button></form>`);
 $("#configFile").onchange=async e=>{try{let f=e.target.files[0];if(!f||f.size>1024*1024)throw Error("Некорректный файл.");let config=JSON.parse(await f.text());let token=config.auth_token||config.accessToken;if(Array.isArray(config)){let c=config.find(x=>x.name==="auth"&&["boosty.to",".boosty.to"].includes(x.domain));if(c){let parsed=JSON.parse(decodeURIComponent(c.value));token=parsed.accessToken}}if(typeof token!=="string")throw Error("В файле нет access token.");$("#token").value=token;$("#modalError").textContent=""}catch(e){$("#modalError").textContent=e.message}};
 $("#tokenForm").onsubmit=async e=>{e.preventDefault();let b=e.target.querySelector("button");b.disabled=true;try{await api("/api/auth/connect",{token:$("#token").value});closeModal();await refresh();toast("Аккаунт подключён. Началась автоматическая синхронизация.")}catch(err){$("#modalError").textContent=err.message;b.disabled=false}};
}
function addAuthorModal(){modal("Добавить автора",`<p>Вставьте ссылку на страницу Boosty или имя автора. Для публичного профиля токен необязателен.</p><form id="authorForm"><input class="field full" id="authorUrl" placeholder="https://boosty.to/author" required><button class="btn primary full" style="margin-top:12px" type="submit">Найти и добавить</button></form>`);$("#authorForm").onsubmit=async e=>{e.preventDefault();let b=e.target.querySelector("button");b.disabled=true;try{let r=await api("/api/authors/add",{url:$("#authorUrl").value});closeModal();await refresh();toast("Добавлен: "+r.author.name)}catch(err){$("#modalError").textContent=err.message;b.disabled=false}}}
function seriesItems(x,key){
 const tag=key||[...state.selectedTags].find(k=>tagsOf(x).some(t=>t.key===k))||tagsOf(x)[0].key;
 const name=tagsOf(x).find(t=>t.key===tag)?.title||"Серия";
 let items=state.items.filter(y=>y.author_id===x.author_id&&y.downloaded&&y.files?.some(f=>f.exists)&&tagsOf(y).some(t=>t.key===tag));
 items.sort((a,b)=>a.published.localeCompare(b.published)||collator.compare(a.title,b.title)||a.id-b.id);
 return {items,tag,name};
}
function preview(id,seriesTag){
 let x=state.items.find(i=>i.id===id);if(!x)return;
 let files=(x.files||[]).filter(f=>f.exists);
 if(files.length&&!demo()){
  let series=seriesItems(x,seriesTag),i=series.items.findIndex(y=>y.id===x.id);
  if(i<0){series.items=[x];i=0}
  modal("Локальное видео",`<h3>${esc(x.title)}</h3><div class="series-navigation"><div class="muted">${esc(series.name)} · ${i+1} / ${series.items.length} · от старых к новым</div><div class="series-controls"><button class="btn" id="previousEpisode" ${i>0?"":"disabled"}>← Предыдущая</button><select class="field" id="episodeChoice" aria-label="Серия">${series.items.map(y=>`<option value="${y.id}" ${y.id===x.id?"selected":""}>${esc(y.published)} · ${esc(y.title)}</option>`).join("")}</select><button class="btn" id="nextEpisode" ${i<series.items.length-1?"":"disabled"}>Следующая →</button></div></div><video class="local-video" id="localPlayer" controls preload="metadata" src="/api/media/${files[0].id}"></video><div class="player-controls"><select class="field" id="videoPart">${files.map(f=>`<option value="${f.id}">Часть ${f.part_no} · ${esc(f.quality)} · ${size(f.bytes)}</option>`).join("")}</select><button class="btn" id="openVideoFolder">Открыть папку</button></div><p id="filePath">${esc(files[0].path)}</p>`);
  $("#previousEpisode").onclick=()=>{if(i>0)preview(series.items[i-1].id,series.tag)};
  $("#nextEpisode").onclick=()=>{if(i<series.items.length-1)preview(series.items[i+1].id,series.tag)};
  $("#episodeChoice").onchange=e=>preview(+e.target.value,series.tag);
  $("#videoPart").onchange=e=>{let f=files.find(v=>String(v.id)===e.target.value);$("#localPlayer").src="/api/media/"+f.id;$("#filePath").textContent=f.path};
  $("#openVideoFolder").onclick=()=>api("/api/media/"+$("#videoPart").value+"/folder",{}).catch(e=>toast(e.message));return;
 }
 modal("Публикация",`<div class="modalpreview">${esc(x.emoji)}</div><b>${esc(x.title)}</b><p>${esc(x.author_name)} · ${esc(x.published)} · ${esc(x.kind)} · ${esc(x.category)}</p>${eligible(x)?`<button class="btn primary full" id="previewAdd">↓ Скачать</button>`:""}${postUrl(x)?`<a class="btn full" style="margin-top:8px" href="${esc(postUrl(x))}" target="_blank" rel="noopener noreferrer">Открыть в Boosty ↗</a>`:""}`);if($("#previewAdd"))$("#previewAdd").onclick=()=>{closeModal();downloadPlan([id])}
}
function toggleTag(key){if(state.selectedTags.has(key))state.selectedTags.delete(key);else state.selectedTags.add(key);resetSelection();let el=$("#tagList"),top=el?.scrollTop||0;render();if($("#tagList"))$("#tagList").scrollTop=top}
function downloadPlan(ids){
 if(!ids.length)return;
 if(demo())return add(ids);
 if(!state.account){toast("Сначала подключите аккаунт Boosty.");connectModal();return}
 let items=state.items.filter(x=>ids.includes(x.id)&&eligible(x)).sort((a,b)=>a.published.localeCompare(b.published)||collator.compare(a.title,b.title)||a.id-b.id);if(!items.length){toast("Нет новых видео.");return}
 // Backend uses the same priority order for multiple matching tags.
 let groups=new Map();
 for(let x of items){let tags=tagsOf(x),tag=[...state.selectedTags].map(k=>tags.find(t=>t.key===k)).find(Boolean)||tags[0];let k=x.slug+" / "+tag.title;groups.set(k,(groups.get(k)||0)+1)}
 modal("Скачать видео",`<p><b>${items.length} публикаций</b> в ${groups.size} папках. Видео идут от старых к новым. Повторно скачанные файлы пропускаются.</p><div class="plan-path"><span class="muted">Корневая папка</span><b id="planFolder">${esc(state.download_dir)}</b><div class="head-actions"><button class="btn" id="planPick">Выбрать папку</button><button class="btn ghost" id="planManual">Ввести путь</button></div></div><div class="plan-groups">${[...groups].map(([k,v])=>`<div><span>▱ ${esc(k)}</span><b>${v}</b></div>`).join("")}</div><label class="muted" for="quality">Качество видео</label><select class="field full" id="quality">${[["best","Лучшее доступное"],["ultra_hd","До 2160p"],["quad_hd","До 1440p"],["full_hd","До 1080p"],["high","До 720p"],["medium","До 480p"],["low","До 360p"],["lowest","До 240p"],["tiny","До 144p"]].map(([v,n])=>`<option value="${v}" ${state.quality===v?"selected":""}>${n}</option>`).join("")}</select><button class="btn primary full" style="margin-top:15px" id="planConfirm">Начать загрузку (${items.length})</button>`);
 $("#planPick").onclick=()=>chooseFolder(true);$("#planManual").onclick=()=>manualFolder(true);
 $("#planConfirm").onclick=async()=>{state.quality=$("#quality").value;let b=$("#planConfirm");b.disabled=true;try{let r=await api("/api/queue",{ids:items.map(x=>x.id),mode:state.mode,tags:[...state.selectedTags],quality:state.quality});closeModal();state.selected.clear();state.page="downloads";await refresh();toast("Добавлено: "+r.added+" · пропущено: "+r.skipped)}catch(e){if($("#modalError"))$("#modalError").textContent=e.message;b.disabled=false}};
}
function bindSearch(id,key){let el=$(id);if(el)el.oninput=e=>{state[key]=e.target.value;if(key==="search")resetSelection();let pos=e.target.selectionStart;render();$(id).focus();$(id).setSelectionRange(pos,pos)}}
function bindQueue(){
 document.querySelectorAll("[data-job]").forEach(b=>b.onclick=()=>action("Обновление очереди…",()=>api("/api/queue/"+b.dataset.job+"/action",{action:b.dataset.action,mode:state.mode})));
 document.querySelectorAll("[data-control]").forEach(b=>b.onclick=()=>action("Обновление очереди…",()=>api("/api/queue/control",{action:b.dataset.control,mode:state.mode})));
}
function bindSync(){
 const start=()=>action("Запускаю синхронизацию…",async()=>{let r=await api("/api/sync/all",{});state.sync=r.sync;toast("Авторы и каталоги обновляются в фоне.")});
 if($("#syncAll"))$("#syncAll").onclick=start;
 if($("#syncAllBanner"))$("#syncAllBanner").onclick=start;
 if($("#syncStop"))$("#syncStop").onclick=()=>action("Останавливаю синхронизацию…",()=>api("/api/sync/stop",{}));
}
function bind(){
 const on=(id,fn)=>{if($(id))$(id).onclick=fn};
 bindSearch("#search","search");bindSearch("#authorSearch","authorSearch");bindSearch("#tagSearch","tagSearch");
 on("#connect",connectModal);on("#addAuthor",addAuthorModal);
 on("#disconnect",()=>action("Отключение…",async()=>{await api("/api/auth/disconnect",{});toast("Аккаунт отключён. Авторы сохранены.")}));
 bindSync();
 document.querySelectorAll("[data-posts]").forEach(b=>b.onclick=()=>action("Получаю доступные публикации…",async()=>{let r=await api("/api/authors/"+b.dataset.posts+"/posts",{});state.authorFilter=b.dataset.posts;state.page="catalog";state.search="";state.filter="Все";state.selectedTags.clear();state.statusFilter="all";resetSelection();toast("Подгружено публикаций: "+r.count)}));
 document.querySelectorAll("[data-author]").forEach(b=>b.onclick=()=>{state.authorFilter=b.dataset.author;state.filter="Все";state.search="";state.selectedTags.clear();state.statusFilter="all";resetSelection();go("catalog")});
 document.querySelectorAll("[data-go]").forEach(b=>b.onclick=()=>go(b.dataset.go));
 document.querySelectorAll("[data-kind]").forEach(b=>b.onclick=()=>{state.authorFilter="all";state.filter=b.dataset.kind;state.selectedTags.clear();resetSelection();go("catalog")});
 document.querySelectorAll("[data-mode]").forEach(b=>b.onclick=()=>{state.mode=b.dataset.mode;resetSelection();state.selectedTags.clear();state.authorFilter="all";state.authorSearch="";refresh().catch(e=>toast(e.message))});
 document.querySelectorAll("[data-preview]").forEach(b=>b.onclick=()=>preview(+b.dataset.preview));
 document.querySelectorAll("[data-select]").forEach(b=>b.onchange=()=>{b.checked?state.selected.add(+b.dataset.select):state.selected.delete(+b.dataset.select);render()});
 document.querySelectorAll("[data-add]").forEach(b=>b.onclick=()=>downloadPlan([+b.dataset.add]));
 document.querySelectorAll("[data-tag]").forEach(b=>b.onchange=()=>toggleTag(b.dataset.tag));
 document.querySelectorAll("[data-tag-chip]").forEach(b=>b.onclick=()=>{if(!["catalog","library"].includes(state.page))state.page="catalog";toggleTag(b.dataset.tagChip)});
 bindQueue();
 if($("#parallelism"))$("#parallelism").onchange=e=>action("Настраиваю число загрузок…",async()=>{let d=await api("/api/settings/parallelism",{value:Number(e.target.value)});state.parallelism=d.parallelism;toast("Одновременных загрузок: "+d.parallelism)});
 if($("#authorFilter"))$("#authorFilter").onchange=e=>{state.authorFilter=e.target.value;state.selectedTags.clear();resetSelection();render()};
 if($("#kindFilter"))$("#kindFilter").onchange=e=>{state.filter=e.target.value;state.selectedTags.clear();resetSelection();render()};
 if($("#sortFilter"))$("#sortFilter").onchange=e=>{state.sort=e.target.value;state.pageNum=1;render()};
 if($("#statusFilter"))$("#statusFilter").onchange=e=>{state.statusFilter=e.target.value;resetSelection();render()};
 if($("#tagSort"))$("#tagSort").onchange=e=>{state.tagSort=e.target.value;render()};
 on("#clearTags",()=>{state.selectedTags.clear();resetSelection();render()});
 on("#selectAll",()=>{visible().filter(eligible).forEach(x=>state.selected.add(x.id));render()});
 on("#clearSelected",()=>{state.selected.clear();render()});
 on("#bulk",()=>downloadPlan(visible().filter(x=>eligible(x)&&state.selected.has(x.id)).map(x=>x.id)));
 on("#bulkFiltered",()=>downloadPlan(visible().filter(eligible).map(x=>x.id)));
 on("#prevPage",()=>{state.pageNum--;render();$("#main").scrollIntoView({block:"start"})});
 on("#nextPage",()=>{state.pageNum++;render();$("#main").scrollIntoView({block:"start"})});
 on("#folderBtn2",()=>chooseFolder());on("#manualFolder",()=>manualFolder());
}
function add(ids){action("Добавление в демо-очередь…",async()=>{let d=await api("/api/queue",{ids,mode:state.mode});state.selected.clear();toast("Добавлено: "+d.added)})}
function folderUpdated(folder,inPlan){if(!folder)return;state.download_dir=folder;$("#folderShort").textContent=folder.split(/[\\/]/).filter(Boolean).slice(-2).join("\\");if(inPlan&&$("#planFolder"))$("#planFolder").textContent=folder;else render();toast("Папка сохранения обновлена")}
async function chooseFolder(inPlan=false){if(inPlan&&$("#planConfirm"))$("#planConfirm").disabled=true;try{toast("Выберите папку в открывшемся окне Windows…");let d=await api("/api/settings/pick-folder",{});folderUpdated(d.folder,inPlan)}catch(e){toast(e.message);await manualFolder(inPlan)}finally{if(inPlan&&$("#planConfirm"))$("#planConfirm").disabled=false}}
async function manualFolder(inPlan=false){let folder=prompt("Полный путь к папке сохранения:",state.download_dir);if(!folder)return;try{let d=await api("/api/settings/folder",{folder});folderUpdated(d.folder,inPlan)}catch(e){toast(e.message)}}
function go(p){let prev=state.page;state.page=p;state.pageNum=1;state.statusFilter="all";if(p==="library"&&prev!=="library"){state.sort="old"}render()}
document.querySelectorAll(".nav").forEach(b=>b.onclick=()=>go(b.dataset.page));$("#settingsBtn").onclick=()=>go("settings");$("#folderBtn").onclick=()=>chooseFolder();
refresh().catch(e=>{$("#main").textContent="Не удалось загрузить каталог: "+e.message});

let polling=false;
setInterval(async()=>{
 if(polling||state.busy||demo()||!activeSync()&&!state.queue.some(q=>["queued","downloading"].includes(q.status))&&state.page!=="downloads")return;
 polling=true;
 try{
  let d=await api("/api/state?mode="+state.mode);if(state.mode!=="real")return;
  let previous=state.items.filter(x=>x.downloaded).length,previousStatuses=state.queue.map(q=>q.id+":"+q.status).join(","),previousSync=state.sync?.status,previousItems=state.items.length,previousAuthors=state.authors.length,previousCompleted=state.sync?.completed;
  state.queue=d.queue;state.items=d.items;state.authors=d.authors;state.sync=d.sync??state.sync;state.parallelism=d.parallelism??state.parallelism;
  $("#queueBadge").textContent=state.queue.filter(q=>q.status!=="done").length;
  if($("#syncPanel")){$("#syncPanel").innerHTML=syncMarkup();bindSync()}
  if(state.page==="downloads"&&$("#queueList")){$("#queueList").innerHTML=queueRows();if($("#speedStats"))$("#speedStats").innerHTML=speedSummary();bindQueue()}
  else if((previous!==state.items.filter(x=>x.downloaded).length||previousStatuses!==state.queue.map(q=>q.id+":"+q.status).join(",")||previousSync!==state.sync?.status||previousItems!==state.items.length||previousAuthors!==state.authors.length||previousCompleted!==state.sync?.completed)&&!$("#backdrop")&&!["INPUT","SELECT","TEXTAREA"].includes(document.activeElement?.tagName))render();
 }catch{}finally{polling=false}
},1800);
