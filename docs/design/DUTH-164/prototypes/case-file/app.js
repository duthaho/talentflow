(function () {
  "use strict";

  var TF = window.TalentFlowDemo;
  var demo = TF.createDemo();
  var root = document.documentElement;
  root.classList.add("js");

  var $ = function (sel) { return document.querySelector(sel); };
  var register = $("[data-register]");
  var tabs = $("[data-tabs]");
  var logList = $("[data-log]");
  var logEmpty = $("[data-log-empty]");
  var verdict = $("[data-verdict]");
  var live = $("[data-live]");
  var filter = "all";
  var openMenu = null;
  var TERMINAL = ["hired", "rejected", "withdrawn"];

  $("[data-req-id]").textContent = TF.REQUISITION.id;
  $("[data-req-title]").textContent = TF.REQUISITION.title;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function ruleLabel(id, to) {
    var v = demo.check(id, to);
    if (v.ok) return "allowed";
    return { offer_flow: "offers flow", approved_offer_required: "needs offer", invalid_transition: "not allowed" }[v.rule];
  }

  function renderTabs() {
    var counts = { all: demo.candidates().length };
    demo.candidates().forEach(function (c) { counts[c.stage] = (counts[c.stage] || 0) + 1; });
    tabs.textContent = "";
    ["all"].concat(TF.STAGES).forEach(function (stage) {
      var b = el("button", "tab" + (TERMINAL.indexOf(stage) !== -1 ? " tab--terminal" : ""));
      b.type = "button";
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", String(stage === filter));
      b.setAttribute("aria-controls", "register");
      b.tabIndex = stage === filter ? 0 : -1;
      b.dataset.stage = stage;
      b.appendChild(document.createTextNode(stage === "all" ? "All" : TF.LABELS[stage]));
      b.appendChild(el("span", "tab__count", String(counts[stage] || 0)));
      tabs.appendChild(b);
    });
  }

  tabs.addEventListener("click", function (e) {
    var b = e.target.closest(".tab");
    if (!b) return;
    filter = b.dataset.stage;
    render();
    tabs.querySelector('[data-stage="' + filter + '"]').focus();
  });
  tabs.addEventListener("keydown", function (e) {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    var list = Array.prototype.slice.call(tabs.children);
    var i = list.indexOf(document.activeElement);
    var next = list[(i + (e.key === "ArrowRight" ? 1 : -1) + list.length) % list.length];
    filter = next.dataset.stage;
    render();
    tabs.querySelector('[data-stage="' + filter + '"]').focus();
    e.preventDefault();
  });

  function renderRegister() {
    register.textContent = "";
    register.parentNode.id = "register";
    demo.candidates().forEach(function (c, i) {
      var tr = el("tr");
      tr.dataset.id = c.id;
      if (filter !== "all" && c.stage !== filter) tr.className = "is-hidden";
      tr.appendChild(el("td", "cell-no", String(i + 1).padStart(2, "0")));
      tr.appendChild(el("td", "cell-name", c.name));
      var st = el("td");
      st.appendChild(el("span", "stage" + (TERMINAL.indexOf(c.stage) !== -1 ? " stage--terminal" : ""), TF.LABELS[c.stage]));
      tr.appendChild(st);
      tr.appendChild(el("td", "cell-v", "v" + c.version));
      var act = el("td", "cell-act");
      var btn = el("button", "move", "Move");
      btn.type = "button";
      btn.setAttribute("aria-haspopup", "menu");
      btn.setAttribute("aria-expanded", "false");
      btn.setAttribute("aria-label", "Move " + c.name + ", now " + TF.LABELS[c.stage]);
      btn.dataset.id = c.id;
      if (TERMINAL.indexOf(c.stage) !== -1) {
        btn.disabled = true;
        btn.textContent = "Closed";
        btn.setAttribute("aria-label", c.name + " is " + TF.LABELS[c.stage] + ". The case is closed.");
      }
      act.appendChild(btn);
      tr.appendChild(act);
      register.appendChild(tr);
    });
  }

  function closeMenu(returnFocus) {
    if (!openMenu) return;
    openMenu.menu.remove();
    openMenu.button.setAttribute("aria-expanded", "false");
    if (returnFocus) openMenu.button.focus();
    openMenu = null;
  }

  function showMenu(button) {
    closeMenu(false);
    var id = button.dataset.id;
    var c = demo.find(id);
    var menu = el("div", "menu");
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", "Move " + c.name + " to");
    var label = el("div", "menu__label", "Move to");
    label.setAttribute("aria-hidden", "true");
    menu.appendChild(label);
    TF.STAGES.filter(function (s) { return s !== c.stage; }).forEach(function (s) {
      var item = el("button");
      item.type = "button";
      item.setAttribute("role", "menuitem");
      item.tabIndex = -1;
      item.dataset.to = s;
      item.appendChild(el("span", null, TF.LABELS[s]));
      item.appendChild(el("span", "menu__rule", ruleLabel(id, s)));
      menu.appendChild(item);
    });
    button.parentNode.appendChild(menu);
    button.setAttribute("aria-expanded", "true");
    openMenu = { button: button, menu: menu, id: id };
    menu.querySelector('[role="menuitem"]').focus();
  }

  register.addEventListener("click", function (e) {
    var b = e.target.closest(".move");
    if (b) {
      if (openMenu && openMenu.button === b) closeMenu(true); else showMenu(b);
      return;
    }
    var item = e.target.closest('[role="menuitem"]');
    if (item && openMenu) attempt(openMenu.id, item.dataset.to);
  });

  register.addEventListener("keydown", function (e) {
    if (!openMenu) return;
    var items = Array.prototype.slice.call(openMenu.menu.querySelectorAll('[role="menuitem"]'));
    var i = items.indexOf(document.activeElement);
    if (e.key === "Escape") { closeMenu(true); e.preventDefault(); }
    else if (e.key === "ArrowDown") { items[(i + 1) % items.length].focus(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { items[(i - 1 + items.length) % items.length].focus(); e.preventDefault(); }
    else if (e.key === "Home") { items[0].focus(); e.preventDefault(); }
    else if (e.key === "End") { items[items.length - 1].focus(); e.preventDefault(); }
    else if (e.key === "Tab") { closeMenu(false); }
  });

  document.addEventListener("click", function (e) {
    if (openMenu && !openMenu.menu.contains(e.target) && e.target !== openMenu.button) closeMenu(false);
  });

  function stampRow(id, text, ok) {
    var row = register.querySelector('tr[data-id="' + id + '"] .cell-name');
    if (!row) return;
    var old = row.querySelector(".stamp");
    if (old) old.remove();
    var s = el("span", "stamp is-pressing" + (ok ? " stamp--ok" : ""), text);
    s.setAttribute("aria-hidden", "true");
    row.appendChild(s);
  }

  function attempt(id, to) {
    var c = demo.find(id);
    var from = c.stage;
    var result = demo.move(id, to);
    closeMenu(false);
    render();
    var btn = register.querySelector('.move[data-id="' + id + '"]');
    verdict.hidden = false;
    verdict.textContent = "";
    if (result.ok) {
      verdict.className = "verdict verdict--ok";
      verdict.appendChild(el("b", null, "ENTERED "));
      verdict.appendChild(document.createTextNode(c.name + ": " + TF.LABELS[from] + " → " + TF.LABELS[to] + ", now v" + result.entry.version + "."));
      stampRow(id, "Entered", true);
      live.textContent = c.name + " moved from " + TF.LABELS[from] + " to " + TF.LABELS[to] + ". Version " + result.entry.version + ". Audit entry and event recorded.";
    } else {
      verdict.className = "verdict";
      verdict.appendChild(el("b", null, "REFUSED 422 "));
      verdict.appendChild(document.createTextNode("“" + result.detail + "”"));
      stampRow(id, "Refused", false);
      live.textContent = "Move refused. " + result.detail + ".";
    }
    (btn || verdict).focus();
  }

  function renderLog() {
    logList.textContent = "";
    var entries = demo.log();
    logEmpty.hidden = entries.length > 0;
    entries.forEach(function (entry, i) {
      var li = el("li");
      li.appendChild(el("span", "log__time", entry.audit.occurred_at.replace("T", " ").replace(".000Z", "Z")));
      var what = el("span", "log__what");
      what.appendChild(el("b", null, entry.audit.action));
      what.appendChild(document.createTextNode(" " + entry.candidate.name + " · " + entry.from + " → " + entry.to + " · v" + (entry.version - 1) + "→v" + entry.version));
      li.appendChild(what);
      var d = el("details");
      if (i === 0) d.open = true;
      d.appendChild(el("summary", null, "Outbox event " + entry.envelope.type));
      d.appendChild(el("pre", null, JSON.stringify(entry.envelope, null, 2)));
      li.appendChild(d);
      logList.appendChild(li);
    });
  }

  function render() {
    renderTabs();
    renderRegister();
    renderLog();
  }

  $("[data-reset]").addEventListener("click", function () {
    demo.reset();
    filter = "all";
    verdict.hidden = true;
    render();
    live.textContent = "Demo reset. The file is back to its first page.";
  });

  document.addEventListener("click", function (e) {
    var a = e.target.closest("[data-focus-demo]");
    if (!a) return;
    e.preventDefault();
    var target = document.getElementById("demo");
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    target.scrollIntoView({ behavior: reduce ? "auto" : "smooth" });
    target.focus({ preventScroll: true });
  });

  var toggle = $("[data-theme-toggle]");
  function syncToggle() {
    var dark = root.dataset.theme ? root.dataset.theme === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    toggle.textContent = dark ? "Light" : "Dark";
    toggle.setAttribute("aria-pressed", String(dark));
    toggle.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
  }
  toggle.addEventListener("click", function () {
    var dark = toggle.getAttribute("aria-pressed") === "true";
    root.dataset.theme = dark ? "light" : "dark";
    syncToggle();
  });
  var params = new URLSearchParams(location.search);
  var requested = params.get("theme");
  if (requested === "light" || requested === "dark") root.dataset.theme = requested;
  syncToggle();

  render();
})();
