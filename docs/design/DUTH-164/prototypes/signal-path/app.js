(function () {
  "use strict";

  var TF = window.TalentFlowDemo;
  var demo = TF.createDemo();
  var root = document.documentElement;
  root.classList.add("js");

  var $ = function (sel) { return document.querySelector(sel); };
  var lanes = $("[data-lanes]");
  var step = $("[data-step]");
  var path = $("[data-path]");
  var envelope = $("[data-envelope]");
  var refusal = $("[data-refusal]");
  var live = $("[data-live]");
  var selected = null;
  var TERMINAL = ["hired", "rejected", "withdrawn"];
  var RULE_HINT = { offer_flow: "offers flow only", approved_offer_required: "needs approved offer", invalid_transition: "not in table" };

  $("[data-req-id]").textContent = TF.REQUISITION.id;
  $("[data-req-title]").textContent = TF.REQUISITION.title;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function render(focusKey) {
    lanes.textContent = "";
    var sel = selected ? demo.find(selected) : null;
    TF.STAGES.forEach(function (stage, i) {
      var li = el("li", "lane" + (TERMINAL.indexOf(stage) !== -1 ? " lane--terminal" : ""));
      var name = el("span", "lane__name");
      name.appendChild(el("i", null, "S" + (i + 1)));
      name.appendChild(document.createTextNode(TF.LABELS[stage]));
      li.appendChild(name);
      var body = el("div", "lane__body");
      demo.candidates().filter(function (c) { return c.stage === stage; }).forEach(function (c) {
        var chip = el("button", "chip");
        chip.type = "button";
        chip.dataset.card = c.id;
        chip.setAttribute("aria-pressed", String(selected === c.id));
        chip.appendChild(document.createTextNode(c.name));
        chip.appendChild(el("small", null, "v" + c.version));
        body.appendChild(chip);
      });
      if (sel && sel.stage !== stage) {
        var verdict = demo.check(sel.id, stage);
        var t = el("button", "target " + (verdict.ok ? "target--ok" : "target--no"), verdict.ok ? "Move here" : RULE_HINT[verdict.rule]);
        t.type = "button";
        t.dataset.target = stage;
        t.appendChild(el("span", "sr-only", ": move " + sel.name + " to " + TF.LABELS[stage] + (verdict.ok ? "" : ", the server will refuse this")));
        body.appendChild(t);
      }
      li.appendChild(body);
      lanes.appendChild(li);
    });
    step.textContent = sel ? "2 · Choose where " + sel.name + " goes. Refused moves are allowed to try." : "1 · Select a candidate";
    if (focusKey) {
      var f = lanes.querySelector(focusKey);
      if (f) f.focus();
    }
  }

  function setNodes(states) {
    var nodes = path.querySelectorAll(".node");
    path.classList.remove("is-running");
    envelope.classList.remove("is-running");
    refusal.classList.remove("is-running");
    for (var i = 0; i < nodes.length; i += 1) {
      nodes[i].classList.remove("is-lit", "is-fail", "is-dim");
      if (states[i]) nodes[i].classList.add(states[i]);
    }
    void path.offsetWidth;
    path.classList.add("is-running");
  }

  function attempt(to) {
    var c = demo.find(selected);
    var from = c.stage;
    var result = demo.move(selected, to);
    if (result.ok) {
      setNodes(["is-lit", "is-lit", "is-lit", "is-lit", "is-lit"]);
      $("[data-version]").textContent = "v" + (result.entry.version - 1) + "→v" + result.entry.version;
      refusal.hidden = true;
      envelope.hidden = false;
      $("[data-envelope-type]").textContent = result.entry.envelope.type;
      $("[data-envelope-json]").textContent = JSON.stringify(result.entry.envelope, null, 2);
      envelope.classList.add("is-running");
      live.textContent = c.name + " moved from " + TF.LABELS[from] + " to " + TF.LABELS[to] + ". Version " + result.entry.version + ". Audit entry and outbox event written in one transaction.";
      var id = selected;
      selected = null;
      render('[data-card="' + id + '"]');
      step.textContent = "Accepted · " + c.name + " is now " + TF.LABELS[to] + ", v" + result.entry.version + ". Trace below.";
    } else {
      setNodes(["is-lit", "is-fail", "is-dim", "is-dim", "is-dim"]);
      envelope.hidden = true;
      refusal.hidden = false;
      refusal.textContent = "";
      refusal.appendChild(el("b", null, "422 Unprocessable · "));
      refusal.appendChild(document.createTextNode(result.detail));
      refusal.classList.add("is-running");
      live.textContent = "Refused at the guard. " + result.detail + ".";
      $("[data-version]").textContent = "v" + c.version;
      render('[data-target="' + to + '"]');
      step.textContent = "Refused at N2 · " + result.detail;
    }
  }

  lanes.addEventListener("click", function (e) {
    var chip = e.target.closest(".chip");
    if (chip) {
      selected = selected === chip.dataset.card ? null : chip.dataset.card;
      render('[data-card="' + chip.dataset.card + '"]');
      if (selected) live.textContent = demo.find(selected).name + " selected. Choose a target stage.";
      return;
    }
    var t = e.target.closest(".target");
    if (t && selected) attempt(t.dataset.target);
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && selected) {
      var id = selected;
      selected = null;
      render('[data-card="' + id + '"]');
      live.textContent = "Selection cleared.";
    }
  });

  $("[data-reset]").addEventListener("click", function () {
    demo.reset();
    selected = null;
    setNodes([]);
    path.classList.remove("is-running");
    $("[data-version]").textContent = "v—";
    envelope.hidden = true;
    refusal.hidden = true;
    render();
    live.textContent = "Demo reset to the sample data.";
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
    var dark = root.dataset.theme !== "light";
    toggle.textContent = dark ? "Light" : "Dark";
    toggle.setAttribute("aria-pressed", String(dark));
    toggle.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
  }
  toggle.addEventListener("click", function () {
    root.dataset.theme = root.dataset.theme === "light" ? "dark" : "light";
    syncToggle();
  });
  var params = new URLSearchParams(location.search);
  var requested = params.get("theme");
  if (requested === "light" || requested === "dark") root.dataset.theme = requested;
  syncToggle();

  render();
})();
