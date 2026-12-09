/* Obsługa kotłowni – kontrola dzienna elektryka (CD-00001499).
   Logika przeniesiona z prototypu; zapis i odczyt przez endpointy platformy. */
(function(){
"use strict";
var CFG = JSON.parse(document.getElementById("elektryk-config").textContent);
var LIMITS = CFG.limits;
function csrf(){ return document.querySelector("[name=csrfmiddlewaretoken]").value; }
var entries = CFG.entries, deliveries = CFG.deliveries, entriesLoaded = true, isEditor = !!CFG.isEditor;
var NAMES = {
  sol: { prod: "Sól zmiękczająca", unit: "worków", short: "Sól" },
  p138: { prod: "Eurocept P138S", unit: "l", short: "P138S" },
  d280: { prod: "Eurocept D280", unit: "l", short: "D280" }
};
var PROD = {
  sol: { use: "sol_wsyp", stan: "sol_stan_po", legacy: "sol_mag", verb: "Wsypano", u: "worki", int: true },
  p138: { use: "p138_dol", stan: "p138_stan_po", legacy: "p138_mag", verb: "Dolano", u: "l", int: false },
  d280: { use: "d280_dol", stan: "d280_stan_po", legacy: "d280_mag", verb: "Dolano", u: "l", int: false }
};
var PKEYS = ["sol","p138","d280"];
function $(id){ return document.getElementById(id); }
function el(tag, attrs, kids){
  var e = document.createElement(tag);
  if (attrs) for (var k in attrs){
    if (k === "text") e.textContent = attrs[k];
    else if (k === "class") e.className = attrs[k];
    else if (k.slice(0,2) === "on") e.addEventListener(k.slice(2), attrs[k]);
    else if (attrs[k] !== null && attrs[k] !== undefined && attrs[k] !== false) e.setAttribute(k, attrs[k] === true ? "" : attrs[k]);
  }
  (kids || []).forEach(function(c){ if (c) e.appendChild(typeof c === "string" ? document.createTextNode(c) : c); });
  return e;
}
function parseNum(s){
  if (s === null || s === undefined) return NaN;
  s = String(s).trim().replace(/\s/g,"").replace(",",".");
  if (!/^-?\d+(\.\d+)?$/.test(s)) return NaN;
  return parseFloat(s);
}
function fmt(n){ return (typeof n === "number" && isFinite(n)) ? n.toLocaleString("pl-PL",{maximumFractionDigits:3}) : "–"; }
function pad(n){ return (n<10?"0":"")+n; }
function dDate(iso){ var d = new Date(iso); return isNaN(d) ? "–" : pad(d.getDate())+"."+pad(d.getMonth()+1)+"."+d.getFullYear(); }
function dTime(iso){ var d = new Date(iso); return isNaN(d) ? "–" : pad(d.getHours())+":"+pad(d.getMinutes()); }
function monthKey(iso){ var d = new Date(iso); return d.getFullYear()+"-"+pad(d.getMonth()+1); }
var MONTHS = ["styczeń","luty","marzec","kwiecień","maj","czerwiec","lipiec","sierpień","wrzesień","październik","listopad","grudzień"];
function toast(msg, isErr){ var t=$("toast"); t.textContent=msg; t.className = "alert app-toast " + (isErr ? "alert-error" : "alert-success"); t.hidden=false; clearTimeout(toast._t); toast._t=setTimeout(function(){t.hidden=true;},3500); }

function renderToday(){
  ["today-f","today-r"].forEach(function(id){
    var b = $(id); if (!b) return;
    if (!entriesLoaded){ b.hidden = true; return; }
    var key = dDate(new Date().toISOString());
    var todays = entries.filter(function(e){ return dDate(e.d.start) === key; });
    b.hidden = false; b.textContent = "";
    var base = id === "today-f" ? "app-today" : "app-today-r";
    if (todays.length){
      var first = todays[todays.length-1];
      b.className = "alert alert-success " + base;
      b.appendChild(el("b",{text:"✓ Dzisiejsza kontrola wypełniona"}));
      b.appendChild(document.createTextNode(" – " + key + ", godz. " + dTime(first.d.start) + (todays.length > 1 ? " (wpisów dziś: " + todays.length + ")" : "") + "."));
    } else {
      b.className = "alert alert-error " + base;
      b.appendChild(el("b",{text:"Dzisiejsza kontrola nie została jeszcze wypełniona"}));
      b.appendChild(document.createTextNode(" (" + key + ")." + (id === "today-f" ? " Wypełnij formularz poniżej." : "")));
    }
  });
}
var ledgers = {};
function delivProd(d){ return d.produkt || "sol"; }
function delivQty(d){ return typeof d.ilosc === "number" ? d.ilosc : d.worki; }
function computeLedger(){
  PKEYS.forEach(function(p){
    var ev = [];
    deliveries.forEach(function(x){ var d = x.d; var n = d && delivQty(d); if (d && delivProd(d) === p && typeof n === "number" && d.data) ev.push({ t:d.data, kind: d.typ === "inwentaryzacja" ? "set" : "add", n:n, o:0 }); });
    entries.forEach(function(e){ var n = e.d[PROD[p].use]; if (typeof n === "number") ev.push({ t:e.d.start, kind:"use", n:n, id:e.id, o:1 }); });
    ev.sort(function(a,b){ return a.t < b.t ? -1 : a.t > b.t ? 1 : a.o - b.o; });
    var s = null, after = {};
    ev.forEach(function(x){ if (x.kind === "set") s = x.n; else if (x.kind === "add") s = (s||0) + x.n; else { s = (s||0) - x.n; after[x.id] = s; } });
    if (s !== null) s = Math.round(s*1000)/1000;
    for (var k in after) after[k] = Math.round(after[k]*1000)/1000;
    ledgers[p] = { has: ev.length > 0, current: s, lastDate: ev.length ? ev[ev.length-1].t : null, after: after };
  });
}
computeLedger();
function stanPo(e, p){ var L = ledgers[p]; if (L && L.after[e.id] !== undefined) return L.after[e.id]; var lg = e.d[PROD[p].legacy]; return typeof lg === "number" ? lg : null; }
function projected(p, n){ var L = ledgers[p]; return (L && L.has) ? Math.round(((L.current||0) - (isNaN(n) || typeof n !== "number" ? 0 : n))*1000)/1000 : null; }
function bags(n){ if (typeof n !== "number" || !isFinite(n)) return "–"; var a = Math.abs(n), w = a === 1 ? "worek" : (a%10>=2 && a%10<=4 && (a%100<12 || a%100>14)) ? "worki" : "worków"; return fmt(n) + " " + w; }
function qty(p, v){ if (typeof v !== "number" || !isFinite(v)) return "–"; return p === "sol" ? bags(v) : fmt(v) + " l"; }
function valOf(p, d){ return d[PROD[p].stan]; }

var selMonth = "all";
function cell(text, cls){ return el("td",{class:cls||"",text:text}); }
function okCell(val){ var td = el("td"); if (val === "Nie") td.appendChild(el("span",{class:"badge-count",text:"Nie"})); else if (val) td.appendChild(el("span",{class:"app-ok",text:val})); else td.textContent="–"; return td; }
function filtered(){ return selMonth==="all" ? entries : entries.filter(function(e){ return monthKey(e.d.start)===selMonth; }); }
function renderMonths(){
  var s = $("month"), keys = {};
  entries.forEach(function(e){ keys[monthKey(e.d.start)] = 1; });
  var list = Object.keys(keys).sort().reverse();
  s.textContent = "";
  s.appendChild(el("option",{value:"all",text:"Wszystkie miesiące"}));
  list.forEach(function(k){ var p=k.split("-"); s.appendChild(el("option",{value:k,text:MONTHS[parseInt(p[1],10)-1]+" "+p[0]})); });
  if (selMonth!=="all" && !keys[selMonth]) selMonth = "all";
  s.value = selMonth;
}
function renderStock(){
  var box = $("stock"); box.textContent = "";
  var lowCount = 0;
  var items = [];
  PKEYS.forEach(function(p){
    var L = ledgers[p];
    if (L && L.has) items.push([p, NAMES[p].prod + " – magazyn", PROD[p].u, L.current||0, L.lastDate]);
    else if (entries.length && typeof entries[0].d[PROD[p].legacy] === "number") items.push([p, NAMES[p].prod + " – magazyn", PROD[p].u, entries[0].d[PROD[p].legacy], entries[0].d.start]);
  });
  if (items.length){
    items.forEach(function(x){
      var val = x[3], when = x[4];
      var low = typeof val==="number" && val < LIMITS[x[0]];
      if (low) lowCount++;
      box.appendChild(el("div",{class:"process-card"+(low?" app-low-card":"")},[
        el("div",{class:"process-card-bar"}),
        el("div",{class:"process-card-body"},[
          el("div",{class:"process-card-num",text:x[1]}),
          el("div",{class:"process-card-title app-stock-val",text: qty(x[0], val)}),
          el("div",{class:"process-card-desc",text: "Próg zamówienia: " + qty(x[0], LIMITS[x[0]]) + ", stan z " + dDate(when)})
        ]),
        el("div",{class:"process-card-footer"},[ el("span",{class:"status-chip " + (low ? "app-chip-low" : "status-chip--done"), text: low ? "Poniżej normy – zamów" : "W normie"}) ])
      ]));
    });
  }
  document.querySelectorAll("[data-lowbadge]").forEach(function(b){ b.textContent = String(lowCount); b.hidden = lowCount === 0; b.setAttribute("aria-label", lowCount + " poniżej normy"); });
}
function stockCells(tr, e, p){
  tr.appendChild(cell(fmt(e.d[PROD[p].use])));
  var sp = stanPo(e, p);
  tr.appendChild(cell(sp === null ? "–" : fmt(sp), (sp !== null && sp < LIMITS[p]) ? "app-cell-low" : ""));
}
function renderTable(){
  var tb = $("tbody"); tb.textContent = "";
  var rows = filtered();
  $("empty").hidden = rows.length > 0;
  $("count").hidden = !rows.length; $("count").textContent = String(rows.length);
  document.querySelectorAll(".adm-col").forEach(function(c){ c.hidden = !isEditor; });
  rows.forEach(function(e){
    var d = e.d, tr = el("tr");
    tr.appendChild(cell(dDate(d.start),"sticky"));
    tr.appendChild(cell(dTime(d.start)));
    tr.appendChild(cell(fmt(d.sol_duzy)));
    tr.appendChild(cell(fmt(d.sol_maly)));
    stockCells(tr, e, "sol");
    tr.appendChild(cell(fmt(d.p138_zb)));
    stockCells(tr, e, "p138");
    tr.appendChild(cell(fmt(d.d280_zb)));
    stockCells(tr, e, "d280");
    tr.appendChild(cell(d.zrzut === "Inna" ? "Inna: " + (d.zrzut_inna||"") : (d.zrzut||"–"), "wrap"));
    ["pompa1","pompa2","pompa3","pompa4","zawor1","zawor2"].forEach(function(k){
      var td = el("td",{},[ el("div",{style:"font-weight:700",text:d[k+"_n"]||"–"}) ]);
      tr.appendChild(td);
    });
    tr.appendChild(cell(fmt(d.cisnienie)));
    tr.appendChild(cell(fmt(d.licznik_schl)));
    tr.appendChild(cell(fmt(d.licznik_zm)));
    tr.appendChild(cell(d.kolumna||"–"));
    tr.appendChild(okCell(d.czystosc));
    tr.appendChild(cell(d.uwagi||"", "wrap"));
    if (isEditor){
      tr.appendChild(el("td",{},[ el("button",{type:"button",class:"app-del",text:"Usuń",onclick:function(){
        if (!confirm("Usunąć wpis z " + dDate(d.start) + ", " + dTime(d.start) + "? Tej operacji nie można cofnąć.")) return;
        fetch(CFG.deleteUrl.replace("/0/", "/" + e.id + "/"), { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf() } })
          .then(function(r){ if (!r.ok) throw new Error(); entries = entries.filter(function(x){ return x.id !== e.id; }); renderRegister(); setStatus(); toast("Wpis usunięty"); })
          .catch(function(){ toast("Nie udało się usunąć wpisu.", true); });
      }}) ]));
    }
    tb.appendChild(tr);
  });
}
var dlExpanded = false;
function dlLatest(){
  return PKEYS.map(function(p){
    var mine = deliveries.filter(function(x){ return delivProd(x.d) === p; });
    return mine.filter(function(x){ return x.d.typ !== "inwentaryzacja"; })[0] || mine[0];
  }).filter(Boolean);
}
function renderDeliveries(){
  var tb = $("dl-body"); tb.textContent = "";
  $("dl-empty").hidden = deliveries.length > 0;
  $("salt-now").textContent = PKEYS.filter(function(p){ return ledgers[p] && ledgers[p].has; }).map(function(p){ return NAMES[p].short + ": " + qty(p, ledgers[p].current||0); }).join(", ");
  var tg = $("dl-toggle"), latest = dlLatest();
  tg.hidden = !dlExpanded && deliveries.length <= latest.length;
  tg.textContent = dlExpanded ? "Zwiń – pokaż tylko ostatnie dostawy" : "Pokaż całą historię (" + deliveries.length + ")";
  tg.setAttribute("aria-expanded", dlExpanded ? "true" : "false");
  (dlExpanded ? deliveries.slice(0,200) : latest).forEach(function(x){
    var d = x.d, tr = el("tr",{},[
      el("td",{text: dDate(d.data) + ", " + dTime(d.data)}),
      el("td",{text: NAMES[delivProd(d)] ? NAMES[delivProd(d)].prod : "–"}),
      el("td",{text: d.typ === "inwentaryzacja" ? "Inwentaryzacja (stan ustawiony)" : "Dostawa"}),
      el("td",{class:"num",text: (d.typ === "inwentaryzacja" ? "= " : "+ ") + qty(delivProd(d), delivQty(d))})
    ]);
    if (isEditor) tr.appendChild(el("td",{},[ el("button",{type:"button",class:"app-del",text:"Usuń",onclick:function(){
      if (!confirm("Usunąć ten wpis magazynowy? Stan zostanie przeliczony.")) return;
      fetch(CFG.deliveryDeleteUrl.replace("/0/", "/" + x.id + "/"), { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf() } })
        .then(function(r){ if (!r.ok) throw new Error(); deliveries = deliveries.filter(function(y){ return y.id !== x.id; }); renderRegister(); toast("Wpis usunięty"); })
        .catch(function(){ toast("Nie udało się usunąć wpisu.", true); });
    }}) ]));
    tb.appendChild(tr);
  });
}
function renderRegister(){ computeLedger(); renderMonths(); renderStock(); renderTable(); renderDeliveries(); renderToday(); }
function localNow(){ var d = new Date(); return d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate())+"T"+pad(d.getHours())+":"+pad(d.getMinutes()); }
async function addDelivery(){
  var err = $("dl-err"); err.textContent = "";
  var pk = $("dl-prod").value;
  var n = parseNum($("dl-n").value);
  if (isNaN(n) || n < 0){ err.textContent = "Wpisz ilość (liczba, np. 120 lub 37,5)."; return; }
  if (PROD[pk].int && Math.round(n) !== n){ err.textContent = "Sól wpisuj w pełnych workach."; return; }
  if ($("dl-type").value === "dostawa" && n === 0){ err.textContent = "Dostawa musi być większa od zera."; return; }
  var when = new Date($("dl-date").value || localNow());
  if (isNaN(when)){ err.textContent = "Wybierz poprawną datę."; return; }
  var btn = $("dl-add"); btn.disabled = true;
  try {
    var resp = await fetch(CFG.deliveryUrl, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
      body: JSON.stringify({ data: when.toISOString(), produkt: pk, ilosc: n, typ: $("dl-type").value }) });
    var out = null;
    try { out = await resp.json(); } catch(e){ out = null; }
    if (!resp.ok || !out || !out.ok) throw new Error(out && out.error ? out.error : "");
    deliveries.push(out.delivery);
    deliveries.sort(function(a,b){ return a.d.data < b.d.data ? 1 : a.d.data > b.d.data ? -1 : 0; });
    renderRegister();
    $("dl-n").value = ""; $("dl-date").value = localNow(); toast("Zapisano. Stan " + NAMES[pk].short + " przeliczony.");
  } catch(e){ err.textContent = (e && e.message) ? e.message : "Nie udało się zapisać. Spróbuj ponownie."; }
  btn.disabled = false;
}

function csvEsc(x){ x = (x===undefined||x===null) ? "" : String(x); return /[;"\n\r]/.test(x) ? '"' + x.replace(/"/g,'""') + '"' : x; }
function num(x){ return (typeof x === "number" && isFinite(x)) ? String(x).replace(".",",") : ""; }
function exportCsv(){
  var rows = filtered();
  if (!rows.length){ toast("Brak wpisów do pobrania.", true); return; }
  var head = ["Data","Godzina","Sól – zbiornik duży [%]","Sól – zbiornik mały [%]","Sól – wsypano [worki]","Sól – stan magazynu po [worki]","Eurocept P138S – zbiornik [%]","Eurocept P138S – dolano [l]","Eurocept P138S – stan magazynu po [l]","Eurocept D280 – zbiornik [%]","Eurocept D280 – dolano [l]","Eurocept D280 – stan magazynu po [l]","Zrzut wody do kanału – przyczyna","Pompa 1 – nastawa","Pompa 2 – nastawa","Pompa 3 – nastawa","Pompa 4 – nastawa","Zawór 1 – nastawa","Zawór 2 – nastawa","Ciśnienie wody miejskiej [bar]","Stan licznika wody schładzacza","Stan licznika stacji zmiękczania wody","Nr pracującej kolumny","Czystość pomieszczenia","Uwagi"];
  var lines = [head.map(csvEsc).join(";")];
  rows.forEach(function(e){ var d = e.d; lines.push([dDate(d.start),dTime(d.start),num(d.sol_duzy),num(d.sol_maly),num(d.sol_wsyp),num(stanPo(e,"sol")),num(d.p138_zb),num(d.p138_dol),num(stanPo(e,"p138")),num(d.d280_zb),num(d.d280_dol),num(stanPo(e,"d280")),d.zrzut==="Inna"?"Inna: "+(d.zrzut_inna||""):d.zrzut,d.pompa1_n,d.pompa2_n,d.pompa3_n,d.pompa4_n,d.zawor1_n,d.zawor2_n,num(d.cisnienie),num(d.licznik_schl),num(d.licznik_zm),d.kolumna,d.czystosc,d.uwagi].map(csvEsc).join(";")); });
  var url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  var a = el("a", { href: url, download: "Obsluga_kotlowni_" + (selMonth==="all" ? "wszystkie" : selMonth) + ".csv" });
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(function(){ URL.revokeObjectURL(url); }, 1000);
}
function setStatus(){ $("reg-status").textContent = entries.length ? "Liczba wpisów: " + entries.length : ""; }

renderRegister();
setStatus();
$("month").addEventListener("change", function(){ selMonth = this.value; renderTable(); });
$("csv").addEventListener("click", exportCsv);
$("dl-add").addEventListener("click", addDelivery);
$("dl-toggle").addEventListener("click", function(){ dlExpanded = !dlExpanded; renderDeliveries(); });
setInterval(renderToday, 60000);
$("dl-date").value = localNow();
$("dl-prod").addEventListener("change", function(){ $("dl-n-label").textContent = "Ilość [" + PROD[this.value].u + "]"; });
})();
