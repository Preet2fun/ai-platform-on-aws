(function(){
"use strict";
var PAGES=Array.prototype.slice.call(document.querySelectorAll(".page"));
var TABS=Array.prototype.slice.call(document.querySelectorAll("nav.tabs a"));
var tocBox=document.getElementById("toc");
var mermaidReady=typeof mermaid!=="undefined";
if(mermaidReady){mermaid.initialize({startOnLoad:false,theme:"dark",securityLevel:"strict",flowchart:{htmlLabels:true,curve:"basis"},sequence:{useMaxWidth:true,mirrorActors:false,wrap:true,width:170,height:46,actorFontSize:14,messageFontSize:14,noteFontSize:14,boxMargin:8,messageMargin:36},themeVariables:{fontFamily:"system-ui,sans-serif"}});}
function slugFromHash(){var h=location.hash.replace(/^#\/?/,"").split("/")[0];return PAGES.some(function(p){return p.id==="p-"+h})?h:"overview";}
function renderDiagrams(scope){
  if(!mermaidReady)return;
  var nodes=scope.querySelectorAll("pre.mermaid:not([data-processed])");
  if(!nodes.length)return;
  mermaid.run({nodes:nodes}).catch(function(e){console.error("mermaid",e);Array.prototype.forEach.call(nodes,function(n){if(!n.hasAttribute("data-processed")){n.style.color="#f06a6a";n.style.whiteSpace="pre";n.textContent="Diagram could not be rendered: "+(e&&e.message||e);}});});
}
function buildToc(page){
  var hs=page.querySelectorAll("h2[id]");var out="<h4>On this page</h4>";
  Array.prototype.forEach.call(hs,function(h){out+='<a href="#'+page.id.slice(2)+'/'+h.id+'">'+h.textContent+'</a>';});
  tocBox.innerHTML=out;
}
function show(){
  var slug=slugFromHash();
  PAGES.forEach(function(p){p.classList.toggle("on",p.id==="p-"+slug)});
  TABS.forEach(function(t){t.setAttribute("aria-selected",t.dataset.page===slug?"true":"false")});
  var page=document.getElementById("p-"+slug);buildToc(page);renderDiagrams(page);
  var anchor=location.hash.split("/")[1];
  if(anchor){var el=document.getElementById(anchor);if(el)el.scrollIntoView();}else{window.scrollTo(0,0);}
  document.title=page.dataset.title+" | "+document.body.dataset.name;
}
window.addEventListener("hashchange",show);
window.addEventListener("beforeprint",function(){PAGES.forEach(renderDiagrams)});
show();
/* copy buttons */
Array.prototype.forEach.call(document.querySelectorAll("pre.code"),function(pre){
  var b=document.createElement("button");b.className="copy";b.type="button";b.textContent="copy";
  b.addEventListener("click",function(){var t=pre.innerText.replace(/\ncopy$/,"");navigator.clipboard&&navigator.clipboard.writeText(t).then(function(){b.textContent="copied";setTimeout(function(){b.textContent="copy"},1200)});});
  pre.appendChild(b);
});
/* search over page text */
var input=document.getElementById("q"),box=document.getElementById("results");
var index=PAGES.map(function(p){return{slug:p.id.slice(2),title:p.dataset.title,text:p.textContent.replace(/\s+/g," ")}});
function esc(s){return s.replace(/[&<>]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;"}[c]})}
input.addEventListener("input",function(){
  var q=input.value.trim().toLowerCase();if(q.length<2){box.style.display="none";return;}
  var html="",n=0;
  index.forEach(function(p){var low=p.text.toLowerCase(),i=low.indexOf(q);var c=0;while(i>=0&&c<3&&n<14){var s=Math.max(0,i-50),e=Math.min(p.text.length,i+q.length+80);html+='<a href="#'+p.slug+'"><b>'+esc(p.title)+'</b> '+esc(p.text.slice(s,i))+"<b>"+esc(p.text.slice(i,i+q.length))+"</b>"+esc(p.text.slice(i+q.length,e))+"</a>";c++;n++;i=low.indexOf(q,i+q.length+80);}});
  box.innerHTML=html||'<a href="#overview">No match</a>';box.style.display="block";
});
document.addEventListener("keydown",function(e){if(e.key==="Escape"){box.style.display="none";input.blur();}if(e.key==="/"&&document.activeElement!==input){e.preventDefault();input.focus();}});
box.addEventListener("click",function(){box.style.display="none";input.value="";});
})();
