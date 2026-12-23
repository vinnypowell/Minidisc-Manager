// ---- the record crate: flick through the saved albums, pull a sleeve out, play a side on the turntable
// Uses the page's own playing code (speakers, this PC's gapless player, the speaker's status).
const Crate=(()=>{
document.head.append(el("style",{textContent:`
#crateview{position:fixed;inset:0;z-index:20;display:flex;flex-direction:column;user-select:none;color:#f3eadc;
  background:radial-gradient(ellipse at 50% 30%,#2b2622,#17151a 75%);overflow:hidden}
#crateview[hidden]{display:none}
#crateview button,#crateview select{background:#3a332d;color:#f3eadc;border:1px solid #6b5d50;color-scheme:dark}
#chead{display:flex;gap:10px;align-items:center;padding:10px 16px;flex-wrap:wrap}
#chead b{font-size:18px;margin-right:auto}
#chint{text-align:center;opacity:.55;font-size:13px}
.cview{flex:1;min-height:0;position:relative;display:none}.cview.on{display:block}
.cbar{position:absolute;bottom:18px;width:100%;display:flex;gap:10px;justify-content:center;align-items:center;flex-wrap:wrap;z-index:6}
.cscene{position:absolute;inset:0;pointer-events:none}.cscene>*{pointer-events:auto}
#ccrate{pointer-events:none!important}
#cstage{position:absolute;left:50%;top:52%;width:320px;height:320px;margin:-160px 0 0 -160px;perspective:1100px;perspective-origin:50% -20%;clip-path:inset(-100% -100% 35px -100%)}
.csleeve{position:absolute;inset:0;transform-origin:50% 100%;transition:transform .45s cubic-bezier(.3,.8,.3,1),filter .45s;box-shadow:0 -2px 14px #000a;background:#2a2630;cursor:pointer;
  display:grid;place-items:center;text-align:center;font:600 22px Georgia,serif;overflow:hidden}
.csleeve img{width:100%;height:100%;object-fit:cover;pointer-events:none}
#ccrate{position:absolute;left:50%;top:52%;width:400px;height:125px;margin:90px 0 0 -200px;z-index:55;pointer-events:none;
  background:repeating-linear-gradient(#8a5a32 0 44px,#2a1a0d 44px 50px);border-radius:4px;box-shadow:0 30px 40px #000b}
#ccrate::before,#ccrate::after{content:"";position:absolute;top:-8px;bottom:0;width:22px;background:#6e4524;border-radius:3px}
#ccrate::before{left:-6px}#ccrate::after{right:-6px}
#clabel{position:absolute;left:50%;top:42px;transform:translateX(-50%);background:#f1e6cf;color:#2a1a0d;padding:5px 18px;font:600 14px Georgia,serif;white-space:nowrap;max-width:340px;overflow:hidden;text-overflow:ellipsis;border-radius:2px}
#ccard{position:absolute;left:50%;top:45%;width:360px;height:360px;margin:-180px 0 0 -250px;perspective:1400px}
#cflip{position:absolute;inset:0;cursor:pointer;transform-style:preserve-3d;transition:transform .7s;z-index:2}
#ccard.back #cflip{transform:rotateY(180deg)}
.cface{position:absolute;inset:0;backface-visibility:hidden;box-shadow:0 12px 36px #000c;background:#2a2630;overflow:hidden}
.cface img{width:100%;height:100%;object-fit:cover}
#crear{transform:rotateY(180deg);background:#e9dfca;color:#241c14;padding:16px 18px}
#csheet{height:100%;overflow:hidden;font-size:20px;line-height:1.3;overflow-wrap:anywhere}
#csheet h2{margin:0;font:700 1.35em Georgia,serif}#csheet small{display:block;font-size:.8em;opacity:.7}
#csheet h3{margin:.55em 0 .15em;font-size:.85em;text-transform:uppercase;letter-spacing:1px;border-bottom:1px solid #0003;cursor:pointer}
#csheet h3:hover{color:#b8432f}
#csheet.two #ctracks{display:grid;grid-template-columns:1fr 1fr;column-gap:14px}
.ctrk{padding:0 .3em;cursor:pointer;border-radius:3px}.ctrk:hover{background:#0001}.ctrk.on{background:#b8432f;color:#fff}
#cpeek{position:absolute;width:340px;height:340px;top:10px;left:10px;border-radius:50%;transition:left .6s .15s}
#cpeek::after{content:"";position:absolute;inset:0;border-radius:50%;background:repeating-radial-gradient(circle,transparent 0 2px,#0004 2px 3px),conic-gradient(from 20deg,transparent,#fff3 12%,transparent 25%,transparent 50%,#fff3 62%,transparent 75%)}
#cpeek i{position:absolute;inset:32%;border-radius:50%;background-size:cover;z-index:1}
#ccard.out #cpeek{left:165px}
#cpeek.slow{transition:left 1.2s ease-in-out}
#cv-deck.on{display:flex;flex-direction:column}
#cdeck{flex:1;min-height:0;position:relative;margin:0 10px}
#ccanvas{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:none;border:0;cursor:default}
#cnow{text-align:center;font-size:16px;padding:6px 10px}
#cv-deck .cbar{position:static;padding:0 8px 16px}
`}));
const root=el("div",{id:"crateview",hidden:true});
root.innerHTML=`
<div id="chead"><b>Record crate</b>
  <label>Play on <select id="cwhere"></select></label><select id="cversion" title="Stereo or surround"></select>
  <label>Turntable <select id="ctable"></select></label><button id="cclose">Close</button></div>
<div id="chint"></div>
<div class="cview" id="cv-crate">
  <div class="cscene"><div id="cstage"></div><div id="ccrate"><span id="clabel"></span></div></div>
  <div class="cbar"><button id="cprev">◀ Flick back</button><button id="cpull">Pull it out</button><button id="cnext">Flick on ▶</button><button id="crnd">Surprise me</button></div>
</div>
<div class="cview" id="cv-pulled">
  <div class="cscene"><div id="ccard"><div id="cpeek"><i></i></div><div id="cflip"><div class="cface" id="cfront"></div><div class="cface" id="crear"></div></div></div></div>
  <div class="cbar" id="csidebar"></div>
</div>
<div class="cview" id="cv-deck">
  <div id="cdeck"><canvas id="ccanvas" width="660" height="600"></canvas></div>
  <div id="cnow"></div>
  <div class="cbar"><button id="cput">■ Stop and put it away</button><button id="cback">◀◀ Previous track</button><button id="cpause">Pause</button><button id="cskip">Next track ▶▶</button><button id="cover_">Turn the record over</button><button id="clook">Look at the sleeve</button>
    <label>Volume <input id="cvol" type="range" min="0" max="100" style="vertical-align:middle"></label></div>
</div>`;
document.body.append(root);

let shelf=[],pos=0,view="crate",out=null,busy=false,now=null,table=null,spin=0;
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const mod=i=>((i%shelf.length)+shelf.length)%shelf.length;
const sleeves=()=>$("cstage").children;
const hints={crate:"Mouse wheel, arrow keys or drag to flick. Click the front sleeve to pull it out.",
  pulled:"Choose a side or the whole album, or turn the sleeve over and click a track.",deck:""};
function size(){
  const w=root.clientWidth, h=$("cv-"+view).clientHeight;
  if(!w||!h)return;
  for(const [n,across,down] of [["crate",620,640],["pulled",560,470]])
    $("cv-"+n).firstElementChild.style.transform=`scale(${Math.max(.6,Math.min(2.2,w/across,h/down))})`;
}
addEventListener("resize",size);
function show(v){
  view=v;
  for(const n of ["crate","pulled","deck"])$("cv-"+n).classList.toggle("on",n===v);
  $("chint").textContent=hints[v];
  root.style.background=v==="deck"?"#17151a":"";          // the turntable pictures are drawn on this colour
  size();
}

// ---- sides
const sidesOf=a=>{let first=0;return a.counts.map((count,i)=>{
  const side={name:a.counts.length>1?String.fromCharCode(65+i):"",first,end:first+count};first+=count;return side})};
const sideOf=(a,n)=>sidesOf(a).find(s=>n<s.end)||sidesOf(a).at(-1);

// ---- the crate, which goes round: a flicked sleeve is lifted over the others to the back
const place=k=>`translateY(${-Math.min(k,5)*26}px) translateZ(${-Math.min(k,5)*55}px) rotateX(${k?6:-4}deg)`;
function settle(d,k){d.style.zIndex=50-Math.min(k,45);d.style.transform=place(k);d.style.filter=`brightness(${1-Math.min(k,4)*.17})`;d.style.visibility=k>5?"hidden":""}
function arrange(){
  [...sleeves()].forEach((d,n)=>settle(d,mod(n-pos)));
  const a=shelf[pos];$("clabel").textContent=a?a.artist+" — "+a.album:"Nothing saved yet";
}
function build(){
  $("cstage").textContent="";
  shelf.forEach((a,i)=>{
    const d=el("div",{className:"csleeve"});
    d.append(a.cover?el("img",{src:a.cover,alt:""}):a.artist+" – "+a.album);
    d.onclick=()=>{if(!busy)i===pos?pull():flickTo(i)};
    $("cstage").append(d);
  });
  arrange();
}
function go(step){
  if(busy||shelf.length<2)return;
  busy=true;
  const mover=sleeves()[step>0?pos:mod(pos-1)];
  const back=Math.min(shelf.length-1,5), from=step>0?0:back, to=back-from;
  pos=mod(pos+step);arrange();
  mover.style.transition="none";mover.style.visibility="";mover.style.zIndex=50-from;
  setTimeout(()=>mover.style.zIndex=50-to,220);
  mover.animate([{transform:place(from)},{transform:`translateY(-335px) translateZ(${-from*55}px)`,offset:.4},
    {transform:`translateY(-345px) translateZ(${-to*55}px)`,offset:.6},{transform:place(to)}],{duration:480,easing:"ease-in-out"});
  setTimeout(()=>{mover.style.transition="";busy=false;arrange()},500);
}
async function flickTo(i){                    // the shorter way round
  const step=mod(i-pos)<=shelf.length/2?1:-1;
  while(pos!==i&&!root.hidden){go(step);await wait(520)}
}

// ---- the pulled-out sleeve
function dress(a){
  $("cpeek").style.background=a.vinyl;
  $("cpeek").firstChild.style.backgroundImage=a.cover?`url("${a.cover}")`:"";
  $("cfront").textContent="";
  if(a.cover)$("cfront").append(el("img",{src:a.cover,alt:""}));
}
function fit(){                               // the back of the sleeve shrinks its text until it all fits
  const s=$("csheet");let size=20;s.style.fontSize=size+"px";
  while(s.scrollHeight>s.clientHeight&&size>5)s.style.fontSize=(size-=.25)+"px";
}
function pull(){
  const a=shelf[pos];
  if(!a)return;
  out=a;dress(a);
  const sheet=el("div",{id:"csheet",className:a.titles.length>16?"two":""}), list=el("div",{id:"ctracks"});
  sheet.append(el("h2",{textContent:a.album}),el("small",{textContent:[a.artist,a.info].filter(Boolean).join(" · ")}),list);
  for(const side of sidesOf(a)){
    const box=el("div",null,el("h3",{textContent:"▶ "+(side.name?"Side "+side.name:"Tracks"),onclick:()=>start(a,side.first)}));
    for(let n=side.first;n<side.end;n++)
      box.append(el("div",{className:"ctrk"+(now&&now.a===a&&now.n===n?" on":""),textContent:(n+1)+". "+a.titles[n],onclick:()=>start(a,n)}));
    list.append(box);
  }
  $("crear").textContent="";$("crear").append(sheet);
  $("cflip").title="Click to turn the sleeve over";
  const bar=$("csidebar");bar.textContent="";
  bar.append(el("button",{textContent:now?"Back to the turntable":"Put it back",onclick:()=>now?show("deck"):putAway()}),
    el("button",{textContent:"Turn it over",onclick:()=>$("ccard").classList.toggle("back")}));
  for(const side of sidesOf(a))if(side.name)bar.append(el("button",{textContent:"▶ Side "+side.name,onclick:()=>start(a,side.first)}));
  bar.append(el("button",{textContent:"▶ Whole album",onclick:()=>start(a,0,true)}));
  $("ccard").classList.remove("back","out");$("cpeek").classList.remove("slow");
  show("pulled");fit();
  setTimeout(()=>$("ccard").classList.add("out"),30);
}

// ---- playing
const version=a=>target!=="pc"&&a.versions.includes(S.settings.play_version)?S.settings.play_version:
  a.versions.includes("Stereo")?"Stereo":a.versions[0];
function quiet(){                             // stop whatever is sounding
  clip.token++;audio.pause();preview=null;
  if(pc)pcStop();else if(playing_||sent)api("player",{action:"stop"});
  sent=null;showKind();markRows();
}
async function start(a,n,whole=false){
  if(!a.versions.includes("Stereo")&&target==="pc"){alert("This album has no stereo copy to play on this PC.");return}
  clip.token++;audio.pause();preview=null;
  if(!now||now.a!==a)arm.part=null;          // a record just put on: nothing to glide from
  now={a,n,whole,side:sideOf(a,n),on:target,began:Date.now(),seen:false,at:a.marks[n],stamp:0,reported:null,done:false};
  keep({play_album:a.folder});
  show("deck");describe();loadTable(a);
  if(target==="pc"){
    if(playing_&&!pc)api("player",{action:"stop"});
    sent=null;pcStart(a.folder,a.marks[n]);
  }else{
    pcStop();sent=a.folder;
    try{await api("play",{folder:a.folder,version:version(a),device:target,track:n})}catch(e){now=null;show("crate")}
  }
}
function describe(){
  if(!now)return;
  const {a,n,side,whole}=now;
  $("cnow").textContent=(side.name?"Side "+side.name+" · ":"")+a.titles[n]+" — "+a.artist+(whole&&a.counts.length>1?" (whole album)":"")+" · "+targetName();
  $("cover_").hidden=a.counts.length<2;
}
function status(){                            // what is heard now, from this PC's player or the speaker
  if(now.on==="pc")return pc&&pc.folder===now.a.folder?pcStatus():null;
  return sent===now.a.folder?playing_:null;
}
function finish(text){
  now.done=true;now.ended=true;               // Play then starts this side again
  if(now.on==="pc")pcStop();else api("player",{action:"stop"});
  $("cnow").textContent=text;$("cpause").textContent="Play";
}
function follow(){                            // five times a second while something is on the turntable
  if(!now||now.done)return;
  const p=status(), a=now.a;
  if(!p){                                     // not started yet, or stopped from elsewhere
    if(now.seen||Date.now()-now.began>15000){
      now.done=true;$("cpause").textContent="Play";
      $("cnow").textContent=now.at>=a.total-4?"End of the album.":"Stopped.";
    }
    return;
  }
  if(p.state==="error"||p.state==="stopped"){now.done=true;$("cnow").textContent=p.text||"Stopped.";$("cpause").textContent="Play";return}
  if(p.state==="preparing"){$("cnow").textContent=p.text||"Preparing the album…";return}
  if(!now.seen&&(p.index!==now.n||p.seconds>now.at+8)&&Date.now()-now.began<6000)return;         // the speaker has not reached the track yet
  now.seen=true;
  // a speaker reports every couple of seconds: count on from its last word
  if(p.seconds!==now.reported){now.reported=p.seconds;now.stamp=Date.now()}
  now.at=p.seconds+(!p.pc&&p.state==="playing"?Math.min(3,(Date.now()-now.stamp)/1000):0);
  $("cpause").textContent=p.state==="paused"?"Play":"Pause";
  const end=now.side.end;
  if(!now.whole&&end<a.titles.length&&now.at>=a.marks[end]-(p.pc?.1:.5))
    return finish("End of side "+now.side.name+". Turn it over, or put it away.");
  let n=0;while(n+1<(now.whole?a.titles.length:end)&&a.marks[n+1]<=now.at+.3)n++;
  if(n!==now.n){now.n=n;if(now.whole)now.side=sideOf(a,n)}
  describe();
  if(p.volume!==null&&p.volume!==undefined&&document.activeElement!==$("cvol")&&!due)$("cvol").value=p.volume;
}

// ---- the turntable picture
const picture=src=>new Promise((done,fail)=>{const i=new Image();i.onload=()=>done(i);i.onerror=fail;i.src=src});
async function loadTable(a){
  const key=a.folder+"|"+S.settings.tv_deck;
  if(table&&table.key===key)return;
  const mine=table={key,frames:[],arms:[]};
  arm.part=null;
  $("ccanvas").getContext("2d").clearRect(0,0,660,600);
  const r=await api("turntable",{folder:a.folder,deck:S.settings.tv_deck});
  const frames=await Promise.all(r.frames.map(picture)), arms=await Promise.all(r.arms.map(async x=>({img:await picture(x.src),x:x.x,y:x.y})));
  if(table===mine){mine.frames=frames;mine.arms=arms}
}
const arm={part:null,lift:0,moving:false,stamp:0,turn:0};
function moveArm(to,ms){                      // after a skip it lifts, travels across and lowers, as the real arm does
  if(arm.part===null){arm.part=to;arm.lift=0;arm.moving=false}
  if(Math.abs(to-arm.part)>.015)arm.moving=true;
  if(!arm.moving){arm.part=to;return}
  const gap=to-arm.part, step=ms/2500;                      // right across a side in two and a half seconds
  if(Math.abs(gap)>.002&&arm.lift<1){arm.lift=Math.min(1,arm.lift+ms/220);return}
  if(Math.abs(gap)>.002){arm.part=Math.abs(gap)<=step?to:arm.part+Math.sign(gap)*step;return}
  arm.part=to;arm.lift=Math.max(0,arm.lift-ms/220);
  if(!arm.lift)arm.moving=false;
}
function paintTable(){
  const t=performance.now(), ms=Math.min(100,t-arm.stamp);arm.stamp=t;
  if(root.hidden||view!=="deck"||!table||!table.frames.length||!now)return;
  const p=now.done?null:status();
  if(p&&p.state==="playing")for(arm.turn+=ms;arm.turn>=100;arm.turn-=100)spin++;      // ten pictures a second
  const g=$("ccanvas").getContext("2d"), {a,side}=now;
  const from=a.marks[side.first], to=side.end<a.titles.length?a.marks[side.end]:a.total;
  const part=Math.max(0,Math.min(1,(now.at-from)/(to-from||1)));
  g.drawImage(table.frames[spin%table.frames.length],0,0);
  moveArm(part,ms);
  const at=table.arms[Math.round(arm.part*(table.arms.length-1))];
  g.drawImage(at.img,at.x,at.y-8*arm.lift);
}
setInterval(follow,200);
setInterval(paintTable,40);

// ---- putting it away: the record slides home, then the sleeve drops into the crate
async function putAway(){
  if(busy)return;
  busy=true;
  const a=now?now.a:out, fromDeck=view==="deck", mine=now&&!now.done;
  if(mine)quiet();
  now=null;
  if(fromDeck){
    pos=Math.max(0,shelf.indexOf(a));arrange();pull();
    $("cpeek").style.transition="none";$("cpeek").style.left="400px";          // the record, fully out
    await wait(600);
  }
  $("ccard").classList.remove("back");
  $("cpeek").style.transition="";$("cpeek").classList.add("slow");$("cpeek").style.left="";
  $("ccard").classList.remove("out");
  await wait(1500);
  show("crate");
  if(sleeves()[pos])sleeves()[pos].animate([{transform:"translateY(-340px)"},{transform:place(0)}],{duration:600,easing:"ease-in"});
  await wait(620);
  busy=false;
}

// ---- controls
function advance(step){
  if(!now)return;
  const first=now.whole?0:now.side.first, end=now.whole?now.a.titles.length:now.side.end;
  // back: to the start of this track, or to the one before if it has only just begun
  const n=step>0?now.n+1:now.at-now.a.marks[now.n]>3?now.n:Math.max(first,now.n-1);
  if(n>=end)return;
  const p=now.done?null:status();
  if(p&&["playing","paused"].includes(p.state)){playerDo("track",n);now.n=n;now.at=now.a.marks[n];now.began=Date.now();now.seen=false;now.reported=null;
    if(now.whole)now.side=sideOf(now.a,n);describe()}
  else start(now.a,n,now.whole);
}
$("cprev").onclick=()=>go(-1);
$("cnext").onclick=()=>go(1);
$("cpull").onclick=pull;
$("crnd").onclick=async()=>{if(shelf.length>1)await flickTo(mod(pos+1+Math.floor(Math.random()*(shelf.length-1))));pull()};
$("cput").onclick=putAway;
$("cflip").onclick=e=>{if(!busy&&!e.target.closest(".ctrk,h3"))$("ccard").classList.toggle("back")};   // tracks and sides still play
$("cpause").onclick=()=>{
  if(!now)return;
  if(now.done)return start(now.a,now.ended||now.at>=now.a.total-4?now.side.first:now.n,now.whole);
  const p=status();if(p)playerDo(p.state==="paused"?"resume":"pause");
};
$("cskip").onclick=()=>advance(1);
$("cback").onclick=()=>advance(-1);
$("cover_").onclick=()=>{if(now){const s=sidesOf(now.a),i=s.findIndex(x=>x.first===now.side.first);start(now.a,s[(i+1)%s.length].first)}};
$("clook").onclick=()=>{if(now){pos=Math.max(0,shelf.indexOf(now.a));arrange();pull()}};
let due=0;
const volume=()=>{due=0;if(now)playerDo("volume",+$("cvol").value)};
$("cvol").oninput=()=>{if(!due)due=setTimeout(volume,200)};
$("cvol").onchange=()=>{clearTimeout(due);volume();setTimeout(()=>$("cvol").blur(),600)};

function choices(){                           // speaker, sound and turntable, as set in the main window
  const where=$("cwhere");where.textContent="";
  for(const x of speakers)where.append(el("option",{value:x.id,textContent:x.name}));
  where.value=target;
  const a=now?now.a:out||shelf[pos], v=$("cversion");v.textContent="";
  for(const name of target==="pc"?["Stereo"]:(a?a.versions:["Stereo"]))v.append(el("option",{value:name,textContent:name==="Stereo"?"Stereo":name+" surround"}));
  v.value=a?version(a):"Stereo";v.disabled=target==="pc";
  if(!$("ctable").options.length)$("ctable").innerHTML=$("tv_deck").innerHTML;
  $("ctable").value=S.settings.tv_deck;
}
const restart=()=>{if(now&&!now.done)start(now.a,now.n,now.whole)};
$("cwhere").onpointerdown=$("cversion").onpointerdown=$("ctable").onpointerdown=e=>e.stopPropagation();
$("cwhere").onchange=e=>{e.target.blur();const was=now&&!now.done;choose(e.target.value);choices();if(was)start(now.a,now.n,now.whole)};
$("cversion").onchange=e=>{e.target.blur();keep({play_version:e.target.value});if(target!=="pc")restart()};
$("ctable").onchange=e=>{e.target.blur();S.settings.tv_deck=e.target.value;$("tv_deck").value=e.target.value;showDecks();
  api("settings",{changes:{tv_deck:e.target.value}});if(now)loadTable(now.a)};

async function open(){
  if(!S)return;
  root.hidden=false;
  if(speakers.length<2)findDevices(false).then(choices);
  const was=shelf[pos]?.folder||S.settings.play_album;
  if(!shelf.length)$("chint").textContent="Getting your records out…";
  shelf=await api("crate");
  pos=Math.max(0,shelf.findIndex(a=>a.folder===was));
  if(now){const a=shelf.find(x=>x.folder===now.a.folder);if(a)now.a=a;else now=null}
  build();choices();
  show(now?"deck":"crate");
}
function stop(){                              // closing the crate takes its record off; what it did not start is left alone
  if(now&&!now.done){
    if(now.on==="pc")pcStop();
    else if(sent===now.a.folder){api("player",{action:"stop"});sent=null}
  }
  now=null;
  if(!root.hidden)show("crate");
}
const close=()=>{stop();if(CRATEWIN)api("crate_hide");else root.hidden=true};
$("cclose").onclick=close;

let wheelAt=0,dragY=null;
root.addEventListener("wheel",e=>{if(view==="crate"&&Date.now()-wheelAt>180){wheelAt=Date.now();go(Math.sign(e.deltaY)||1)}});
addEventListener("keydown",e=>{
  if(root.hidden||busy||["SELECT","INPUT"].includes(e.target.tagName)||document.querySelector("dialog[open]"))return;
  if(e.key==="Escape"){if(view==="pulled")now?show("deck"):putAway();else if(view==="deck")putAway();else close()}
  if(view!=="crate")return;
  if(["ArrowRight","ArrowUp"].includes(e.key))go(1);
  if(["ArrowLeft","ArrowDown"].includes(e.key))go(-1);
  if(e.key==="Enter"&&e.target.tagName!=="BUTTON")pull();
});
root.addEventListener("pointerdown",e=>{dragY=e.target.closest("button,select,input,label")?null:e.clientY});
root.addEventListener("pointermove",e=>{
  if(view==="crate"&&dragY!==null&&e.buttons&&Math.abs(e.clientY-dragY)>45){go(e.clientY>dragY?1:-1);dragY=e.clientY}
});
root.addEventListener("dragstart",e=>e.preventDefault());

return {open,go,pull,putAway,stop,start:(i,n,w)=>start(shelf[i],n,w),get state(){return {view,pos,busy,now,arm,n:shelf.length}}};
})();
$("opencrate").onclick=async()=>{if(!await api("crate_window"))Crate.open()};   // in a browser (tests) it opens in the page
