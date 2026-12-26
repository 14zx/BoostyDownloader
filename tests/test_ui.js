/* Logic test for the UI's selection across pages, no browser or account needed. */
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
let source=fs.readFileSync(path.join(__dirname,"../app/static/app.js"),"utf8");
source=source.slice(0,source.indexOf('document.querySelectorAll(".nav").forEach(b=>b.onclick=()=>go(b.dataset.page));'));
const context=vm.createContext({console,Intl});
vm.runInContext(source+`
state.page="catalog";
state.authorFilter="1";
state.items=Array.from({length:572},(_,i)=>({id:i+1,author_id:1,kind:i===99?"Фото":"Видео",title:"Эпизод "+i,author_name:"Автор",published:"2026-01-01",available:1,downloaded:i===4,tags:i<300?[{key:"horror",title:"Мир хорроров"}]:[{key:"other",title:"Другая серия"}],emoji:"🎬"}));
state.selectedTags.add("horror");
const one=filtered().length;
const oneReady=filtered().filter(eligible).length;
state.selectedTags.add("other");
const both=filtered().length;
const bothReady=filtered().filter(eligible).length;
const markup=paginated(filtered());
const rendered=(markup.match(/class="card "/g)||[]).length;
state.sort="title";
const titleSorted=filtered()[2].title;
globalThis.result={one,oneReady,both,bothReady,rendered,titleSorted};
`,context);
assert.equal(context.result.one,300);
assert.equal(context.result.oneReady,298);
assert.equal(context.result.both,572);
assert.equal(context.result.bothReady,570);
assert.equal(context.result.rendered,48);
assert.equal(context.result.titleSorted,"Эпизод 2");
console.log("UI filter test: two tags select all 572 records across 48-card pages; downloaded/non-video exclusions verified.");
vm.runInContext(`
state.page="author-profile";state.profileView="feed";state.authorFilter="1";state.filter="Все";state.search="";state.statusFilter="all";state.selectedTags.clear();state.sort="new";
state.authors=[{id:1,name:"Автор",handle:"@author",slug:"author",post_count:3}];
state.items=[
 {id:1,author_id:1,author_name:"Автор",title:"Первый пост",published:"2026-01-03",published_at:Date.UTC(2026,0,3,10)/1000,kind:"Видео",available:1,downloaded:0,tags:[{key:"one",title:"Серия 1"}],tag_first_seen:{one:1000}},
 {id:2,author_id:1,author_name:"Автор",title:"Второй пост",published:"2026-01-03",published_at:Date.UTC(2026,0,3,15)/1000,kind:"Видео",available:1,downloaded:0,tags:[{key:"one",title:"Серия 1"}],tag_first_seen:{one:1000}},
 {id:3,author_id:1,author_name:"Автор",title:"Третий пост",published:"2026-01-06",kind:"Видео",available:1,downloaded:0,excerpt:"<script>alert(1)</script>",tags:[{key:"two",title:"Серия 2"}],tag_first_seen:{two:2000}},
 {id:4,author_id:2,author_name:"Другой",title:"Другой автор",published:"2026-01-07",kind:"Видео",available:1,downloaded:0,tags:[{key:"one",title:"Серия 1"}]}
];
const feedOrder=filtered().map(x=>x.id);
const profile=authorProfile();
state.dateFrom="2026-01-04";const datePosts=filtered().map(x=>x.id);state.dateFrom="";
state.tagSort="firstNew";const tagOrder=availableTags().map(x=>x.key);
state.tagDateFrom="2026-01-04";const tagFilter=filteredTags().map(x=>x.key);state.tagDateFrom="";
state.page="author-profile";state.profileView="tags";const tagMarkup=authorProfile();
globalThis.profileResult={feedOrder,datePosts,tagOrder,tagFilter,profile,tagMarkup};
`,context);
assert.equal(JSON.stringify(context.profileResult.feedOrder),JSON.stringify([3,2,1]));
assert.equal(JSON.stringify(context.profileResult.datePosts),JSON.stringify([3]));
assert.equal(JSON.stringify(context.profileResult.tagOrder),JSON.stringify(["two","one"]));
assert.equal(JSON.stringify(context.profileResult.tagFilter),JSON.stringify(["two"]));
assert.ok(context.profileResult.profile.includes('class="feed-post'));
assert.ok(context.profileResult.profile.includes("&lt;script&gt;"));
assert.ok(!context.profileResult.profile.includes("<script>alert"));
assert.ok(context.profileResult.tagMarkup.includes("Последний пост"));
console.log("Author profile test: reverse chronology, timestamp tie-break, date filters, tag dates and safe excerpt rendering verified.");

// Entire cookie export is parsed locally; fixtures are intentionally fictional.
const token="fake-boosty-access-token-for-tests";
const cookieValue=JSON.stringify({accessToken:token,refreshToken:"fake-unused-refresh",expiresAt:1999999999999});
const partialEncoding=encodeURIComponent(cookieValue).replace(/^%7B/,"{").replace(/%7D$/,"}");
const cookie=(value,domain=".boosty.to")=>({name:"auth",domain,path:"/",value});
const noise={name:"analytics_fake",domain:".boosty.to",value:"unrelated-cookie"};
const parseJSON=value=>vm.runInContext("parseAuthJSON("+JSON.stringify(value)+")",context);
for(const value of [partialEncoding,encodeURIComponent(cookieValue),cookieValue,encodeURIComponent(encodeURIComponent(cookieValue))]){
  assert.equal(parseJSON(JSON.stringify([noise,null,cookie(value)])),token);
}
assert.equal(parseJSON(JSON.stringify({cookies:[cookie(partialEncoding)]})),token);
assert.equal(parseJSON(JSON.stringify(cookie(cookieValue,"boosty.to"))),token);
assert.equal(parseJSON(JSON.stringify({auth_token:token})),token);
assert.equal(parseJSON("\uFEFF"+JSON.stringify({accessToken:"Bearer "+token})),token);
assert.equal(parseJSON(JSON.stringify([cookie(cookieValue),cookie(cookieValue,"boosty.to")])),token);
assert.equal(parseJSON(JSON.stringify([cookie("broken"),cookie(cookieValue)])),token);
assert.throws(()=>parseJSON("[not json"),/Некорректный JSON/);
assert.throws(()=>parseJSON(JSON.stringify([cookie(cookieValue,"evil.example"),noise])),/нет cookie auth/);
assert.throws(()=>parseJSON(JSON.stringify([cookie('{"refreshToken":"fake-unused-refresh"}')])),/accessToken отсутствует/);
assert.throws(()=>parseJSON(JSON.stringify([cookie(cookieValue),cookie(JSON.stringify({accessToken:"another-fake-test-token"}))])),/несколько разных сессий/);
assert.throws(()=>parseJSON(JSON.stringify({accessToken:"invalid token with spaces"})),/Некорректный access token/);
assert.throws(()=>parseJSON("x".repeat(1024*1024+1)),/слишком большой/);
console.log("JSON auth test: full exports, percent encoding, wrappers, configs, invalid and conflicting sessions verified.");
