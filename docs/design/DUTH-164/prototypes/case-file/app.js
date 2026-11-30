(function () {
  "use strict";

  var M = window.TFMotion;
  var UI = window.TFUI;
  var D = window.TalentFlowDemo;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  M.themeToggle("system", UI.refreshTheme);
  UI.init();

  /* Signature 1: the case moves through the real board, the log fills, the seal lands. */
  var LENA = "c0a8f1e2-0003-4f6b-8a10-000000000003";
  var JOURNEY = [
    ["screening", "Mon 09:12", "Moved to Screening"],
    ["interviewing", "Wed 14:40", "Interview loop booked"],
    ["offer_pending_approval", "Fri 10:05", "Offer sent for two approvals"],
    ["offer_approved", "Fri 16:22", "Offer approved and signed"],
  ];
  var board = $("[data-journey-board]");
  var log = $("[data-journey-log]");
  var seal = $("[data-journey-stamp]");
  var accent = function () { return getComputedStyle(document.documentElement).getPropertyValue("--stamp").trim(); };

  function logLine(time, text) {
    var li = document.createElement("li");
    var t = document.createElement("time");
    t.textContent = time;
    var s = document.createElement("span");
    s.textContent = text;
    li.append(t, s);
    log.insertBefore(li, log.firstChild);
    while (log.children.length > 3) log.removeChild(log.lastChild);
  }

  function pressSeal() {
    seal.classList.remove("is-pressing");
    void seal.getBoundingClientRect();
    seal.classList.add("is-on", "is-pressing");
  }

  function journey(ctl) {
    return UI.ready(board).then(function () {
      var chain = ctl.wait(700);
      JOURNEY.forEach(function (step) {
        chain = chain
          .then(function () {
            return ctl.step(function () {
              logLine(step[1], step[2]);
              return UI.moveCard(board, LENA, step[0], accent());
            });
          })
          .then(function () { return ctl.wait(1100); });
      });
      return chain
        .then(function () {
          return ctl.step(function () {
            pressSeal();
            logLine("Fri 16:23", "Hired. Case closed and on file");
          });
        })
        .then(function () { return ctl.wait(3600); })
        .then(function () {
          return ctl.step(function () {
            seal.classList.remove("is-on", "is-pressing");
            log.textContent = "";
            return UI.reset(board);
          });
        });
    });
  }

  if (M.reduce.matches) {
    // Reduced motion: show the finished case instead of animating it.
    $("[data-journey-toggle]").hidden = true;
    UI.ready(board).then(function () {
      JOURNEY.forEach(function (step) {
        UI.moveCard(board, LENA, step[0], accent());
        logLine(step[1], step[2]);
      });
      seal.classList.add("is-on");
    });
  } else {
    M.loop($("[data-journey-toggle]"), $(".hero"), journey);
  }

  /* Signature 2: the magnifier follows the real audit timeline as the section scrolls. */
  var visual = $(".record__visual");
  var lens = $(".record__loupe");
  var lensFrame = $(".record__loupe [data-ui-frame]");
  var sheetFrame = $(".sheet--record [data-ui-frame]");
  var ENTRIES = [402, 474, 526, 578];
  var CX = 1110;
  function placeLens(p) {
    var s = sheetFrame.clientWidth / 1184;
    var y = ENTRIES[0] + p * (ENTRIES[ENTRIES.length - 1] - ENTRIES[0]);
    var size = lens.offsetWidth;
    var x = 10 + (CX - 256) * s - size / 2;
    var top = 10 + (y - 60) * s - size / 2;
    lens.style.transform = "translate(" + x + "px," + top + "px)";
    lensFrame.dataset.cx = String(CX - 120);
    lensFrame.dataset.cy = String(y - 120);
    lensFrame.dataset.cw = "240";
    UI.layout(lensFrame);
  }
  var queued = false;
  function onScroll() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(function () {
      queued = false;
      var r = visual.getBoundingClientRect();
      var vh = window.innerHeight;
      var p = Math.min(1, Math.max(0, (vh * 0.8 - r.top) / (r.height + vh * 0.3)));
      placeLens(M.reduce.matches ? 0 : p);
    });
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", onScroll);
  onScroll();

  /* Signature 3 lives in CSS (scroll-timeline deal); this is the fallback trigger. */
  M.reveal(".spread, .reveal");
  M.countUp("[data-to]");
  M.terminal("[data-terminal]");
  M.copyButtons();

  /* The live demo: same rules as the API's generic stage command. */
  var demo = D.createDemo();
  var tabs = $("[data-tabs]");
  var register = $("[data-register]");
  var verdict = $("[data-verdict]");
  var steps = $("[data-steps]");
  var empty = $("[data-outcome-empty]");
  var history = $("[data-history]");
  var live = $("[data-live]");
  var filter = "all";
  var openMenu = null;
  $("[data-req-title]").textContent = D.REQUISITION.title;

  function label(stage) { return D.LABELS[stage]; }
  function terminal(stage) { return D.ALLOWED[stage].length === 0; }

  function renderTabs() {
    tabs.textContent = "";
    var counts = {};
    demo.candidates().forEach(function (c) { counts[c.stage] = (counts[c.stage] || 0) + 1; });
    ["all"].concat(D.STAGES).forEach(function (stage) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "ftab";
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", String(filter === stage));
      b.tabIndex = filter === stage ? 0 : -1;
      b.dataset.stage = stage;
      b.textContent = stage === "all" ? "All" : label(stage);
      var n = document.createElement("span");
      n.className = "ftab__count";
      n.textContent = String(stage === "all" ? demo.candidates().length : counts[stage] || 0);
      b.appendChild(n);
      tabs.appendChild(b);
    });
  }

  function renderRows() {
    register.textContent = "";
    demo.candidates().forEach(function (c, i) {
      var li = document.createElement("li");
      li.className = "row" + (filter !== "all" && c.stage !== filter ? " is-hidden" : "");
      li.dataset.id = c.id;
      var no = document.createElement("span");
      no.className = "row__no";
      no.textContent = String(i + 1).padStart(2, "0");
      var who = document.createElement("div");
      var name = document.createElement("div");
      name.className = "row__name";
      name.textContent = c.name;
      var stage = document.createElement("span");
      stage.className = "row__stage" + (terminal(c.stage) ? " row__stage--end" : "");
      stage.textContent = label(c.stage);
      who.append(name, stage);
      var act = document.createElement("div");
      act.className = "row__act";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "move";
      btn.textContent = "Move";
      btn.setAttribute("aria-haspopup", "menu");
      btn.setAttribute("aria-expanded", "false");
      btn.setAttribute("aria-label", "Move " + c.name + ", now " + label(c.stage));
      btn.disabled = terminal(c.stage);
      act.appendChild(btn);
      li.append(no, who, act);
      register.appendChild(li);
    });
  }

  function closeMenu(focusButton) {
    if (!openMenu) return;
    var btn = openMenu.previousElementSibling;
    btn.setAttribute("aria-expanded", "false");
    openMenu.remove();
    openMenu = null;
    if (focusButton) btn.focus();
  }

  function showMenu(btn) {
    closeMenu(false);
    var id = btn.closest(".row").dataset.id;
    var c = demo.find(id);
    var menu = document.createElement("ul");
    menu.className = "menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", "Move " + c.name + " to");
    var head = document.createElement("li");
    head.className = "menu__label";
    head.setAttribute("role", "presentation");
    head.textContent = "Move to";
    menu.appendChild(head);
    D.STAGES.filter(function (s) { return s !== c.stage; }).forEach(function (s) {
      var li = document.createElement("li");
      li.setAttribute("role", "none");
      var item = document.createElement("button");
      item.type = "button";
      item.setAttribute("role", "menuitem");
      item.dataset.to = s;
      item.tabIndex = -1;
      item.textContent = label(s);
      li.appendChild(item);
      menu.appendChild(li);
    });
    btn.after(menu);
    btn.setAttribute("aria-expanded", "true");
    openMenu = menu;
    menu.querySelector("[role=menuitem]").focus();
  }

  function stampRow(id, text, ok) {
    var row = register.querySelector('[data-id="' + id + '"]');
    if (!row) return;
    var s = document.createElement("span");
    s.className = "row-stamp is-pressing" + (ok ? " row-stamp--ok" : "");
    s.setAttribute("aria-hidden", "true");
    s.textContent = text;
    row.appendChild(s);
  }

  function attempt(id, to) {
    var c = demo.find(id);
    var from = c.stage;
    var res = demo.move(id, to);
    renderTabs();
    renderRows();
    empty.hidden = true;
    verdict.hidden = false;
    verdict.textContent = "";
    var head = document.createElement("b");
    var body = document.createElement("q");
    if (!res.ok) {
      verdict.className = "outcome__verdict";
      head.textContent = "Refused by the rules";
      body.textContent = res.detail;
      verdict.append(head, body);
      steps.hidden = true;
      stampRow(id, "REFUSED", false);
      live.textContent = "Refused: " + res.detail;
      return;
    }
    verdict.className = "outcome__verdict outcome__verdict--ok";
    head.textContent = "Moved";
    body.textContent = c.name + " is now in " + label(to) + ".";
    verdict.append(head, body);
    steps.hidden = false;
    var items = $$("li", steps);
    items.forEach(function (li) { li.classList.remove("is-done"); });
    items.reduce(function (p, li) {
      return p.then(function () { return M.wait(320); }).then(function () { li.classList.add("is-done"); });
    }, Promise.resolve());
    var h = document.createElement("li");
    h.textContent = c.name + ": " + label(from) + " → " + label(to);
    history.insertBefore(h, history.firstChild);
    stampRow(id, "MOVED", true);
    live.textContent = c.name + " moved to " + label(to) + ". Rules checked, saved with its history, update queued.";
  }

  tabs.addEventListener("click", function (e) {
    var b = e.target.closest(".ftab");
    if (!b) return;
    filter = b.dataset.stage;
    renderTabs();
    renderRows();
    tabs.querySelector('[aria-selected="true"]').focus();
  });
  tabs.addEventListener("keydown", function (e) {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    var all = $$(".ftab", tabs);
    var i = all.indexOf(document.activeElement);
    var next = all[(i + (e.key === "ArrowRight" ? 1 : all.length - 1)) % all.length];
    next.click();
  });
  register.addEventListener("click", function (e) {
    var item = e.target.closest("[role=menuitem]");
    if (item) {
      var id = item.closest(".row").dataset.id;
      closeMenu(false);
      attempt(id, item.dataset.to);
      var btn = register.querySelector('[data-id="' + id + '"] .move');
      if (btn && !btn.disabled) btn.focus();
      return;
    }
    var move = e.target.closest(".move");
    if (move) {
      if (openMenu && openMenu.previousElementSibling === move) closeMenu(true);
      else showMenu(move);
    }
  });
  register.addEventListener("keydown", function (e) {
    if (!openMenu) return;
    var items = $$("[role=menuitem]", openMenu);
    var i = items.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); closeMenu(true); }
    else if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    else if (e.key === "Tab") closeMenu(false);
  });
  document.addEventListener("click", function (e) {
    if (openMenu && !e.target.closest(".row__act")) closeMenu(false);
  });
  $("[data-reset]").addEventListener("click", function () {
    demo.reset();
    filter = "all";
    renderTabs();
    renderRows();
    verdict.hidden = true;
    steps.hidden = true;
    empty.hidden = false;
    history.textContent = "";
    live.textContent = "Demo reset.";
  });

  renderTabs();
  renderRows();
})();
