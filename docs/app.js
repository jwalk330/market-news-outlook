// Market News Outlook PWA. Plain JS, no build step, no tokens.
// All report text comes from the web via the pipeline, so it is always inserted as text, never as HTML.
(function () {
  "use strict";

  const app = document.getElementById("app");
  const cfg = window.APP_CONFIG || {};

  // ---------- helpers ----------
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else node.setAttribute(k, v);
    }
    for (const c of children.flat()) {
      if (c == null || c === false) continue;
      node.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return node;
  }

  function safeUrl(u) {
    try {
      const url = new URL(u);
      return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
    } catch (_) {
      return null;
    }
  }

  function pct(v) {
    return v == null ? "n/a" : (v > 0 ? "+" : "") + v.toFixed(1) + "%";
  }

  function fmtDate(iso) {
    const d = new Date(iso + "T12:00:00");
    return isNaN(d) ? iso : d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });
  }

  async function getJSON(path) {
    const res = await fetch(path, { cache: "no-cache" });
    if (!res.ok) throw new Error(`${path}: ${res.status}`);
    return res.json();
  }

  // ---------- "Run new topic" link (opens GitHub; no token in this app) ----------
  function repoSlug() {
    if (cfg.repo) return cfg.repo;
    const host = location.hostname;
    const m = host.match(/^([^.]+)\.github\.io$/i);
    if (!m) return null;
    const first = location.pathname.split("/").filter(Boolean)[0];
    return first ? `${m[1]}/${first}` : `${m[1]}/${m[1]}.github.io`;
  }
  const runLink = document.getElementById("run-link");
  const slug = repoSlug();
  if (slug) {
    runLink.href = `https://github.com/${slug}/actions/workflows/${cfg.workflow || "research.yml"}`;
  } else {
    runLink.href = "https://github.com/";
    runLink.title = "Set repo in docs/config.js";
  }

  // ---------- hit-rate chart ----------
  function hitRateChart(stats) {
    const bands = (stats && stats.by_confidence_band) || [];
    const overall = (stats && stats.overall) || { n: 0 };
    const wrap = el("section", { class: "card" }, el("h2", { text: "Prediction hit rate" }));
    if (!overall.n) {
      wrap.append(el("p", { class: "muted", text: `No predictions graded yet${stats && stats.open ? ` (${stats.open} open)` : ""}. Hit rates appear once each prediction's horizon has passed.` }));
      return wrap;
    }
    wrap.append(el("p", { class: "big" },
      el("strong", { text: `${overall.hit_rate}%` }), ` of ${overall.n} graded predictions were right`,
      stats.open ? el("span", { class: "muted", text: ` · ${stats.open} open` }) : null));

    const NS = "http://www.w3.org/2000/svg";
    const W = 320, H = 170, padL = 34, padB = 34, padT = 14;
    const plotH = H - padB - padT;
    const bw = (W - padL - 8) / Math.max(bands.length, 1);
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("class", "chart");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Hit rate by confidence band: " +
      bands.map((b) => `${b.band}: ${b.hit_rate == null ? "no data" : b.hit_rate + "% of " + b.n}`).join("; "));
    const mk = (tag, attrs, text) => {
      const n = document.createElementNS(NS, tag);
      for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
      if (text != null) n.textContent = text;
      svg.append(n);
      return n;
    };
    for (const g of [0, 50, 100]) {
      const y = padT + plotH * (1 - g / 100);
      mk("line", { x1: padL, x2: W - 4, y1: y, y2: y, class: g === 50 ? "grid mid" : "grid" });
      mk("text", { x: padL - 6, y: y + 4, class: "axis", "text-anchor": "end" }, `${g}%`);
    }
    bands.forEach((b, i) => {
      const x = padL + i * bw + bw * 0.18;
      const w = bw * 0.64;
      const cx = x + w / 2;
      if (b.hit_rate != null) {
        const h = Math.max(2, (plotH * b.hit_rate) / 100);
        mk("rect", { x, y: padT + plotH - h, width: w, height: h, rx: 3, class: "bar" });
        mk("text", { x: cx, y: padT + plotH - h - 4, class: "val", "text-anchor": "middle" }, `${Math.round(b.hit_rate)}%`);
      } else {
        mk("text", { x: cx, y: padT + plotH - 4, class: "axis", "text-anchor": "middle" }, "—");
      }
      mk("text", { x: cx, y: H - padB + 15, class: "axis", "text-anchor": "middle" }, b.band);
      mk("text", { x: cx, y: H - padB + 28, class: "axis faint", "text-anchor": "middle" }, `n=${b.n}`);
    });
    wrap.append(svg, el("p", { class: "muted small", text: "Bars show how often calls in each confidence band were right. Dashed line = 50% (a coin flip). Small n means little evidence either way." }));
    return wrap;
  }

  // ---------- list view ----------
  async function renderList() {
    document.title = "Market News Outlook";
    const [index, stats] = await Promise.all([
      getJSON("data/index.json"),
      getJSON("data/stats.json").catch(() => null),
    ]);
    app.replaceChildren();
    app.append(hitRateChart(stats));
    const list = el("section", {}, el("h2", { class: "section-title", text: "Reports" }));
    if (!index.reports || !index.reports.length) {
      list.append(el("div", { class: "card muted" },
        "No reports yet. Tap ", el("strong", { text: "Run new topic" }), " to start one, or wait for the weekly run."));
    }
    for (const r of index.reports || []) {
      list.append(el("a", { class: "card report-link", href: `#/r/${encodeURIComponent(r.id)}` },
        el("div", { class: "row" },
          el("span", { class: "topic", text: r.topic }),
          r.dry_run ? el("span", { class: "tag", text: "mock" }) : null),
        el("div", { class: "muted small", text: fmtDate(r.date) }),
        el("div", { class: "chips" },
          (r.top_up || []).map((t) => el("span", { class: "chip up", text: `▲ ${t}` })),
          (r.top_down || []).map((t) => el("span", { class: "chip down", text: `▼ ${t}` })),
          !(r.top_up || []).length && !(r.top_down || []).length ? el("span", { class: "chip", text: "All neutral" }) : null)));
    }
    app.append(list);
  }

  const SIGNALS = { read_through: "Read-through", earnings_drift: "Earnings drift", earnings_in_window: "Earnings in window" };

  // ---------- report view ----------
  function confBar(conf, dir) {
    return el("div", { class: "conf", role: "meter", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(conf), "aria-label": `Confidence ${conf} of 100` },
      el("div", { class: `conf-fill ${dir.toLowerCase()}`, style: `width:${Math.max(0, Math.min(100, conf))}%` }),
      el("span", { class: "conf-label", text: `${conf}/100` }));
  }

  function predictionCard(p) {
    const dir = p.direction;
    const arrow = dir === "UP" ? "▲" : dir === "DOWN" ? "▼" : "■";
    const ev = (p.evidence || []).map((e) => {
      const href = safeUrl(e.url);
      return el("li", {},
        e.derived ? el("div", { class: "small rt", text: `Read-through: ${e.relationship} of ${e.related_to}` }) : null,
        href ? el("a", { href, target: "_blank", rel: "noopener noreferrer nofollow", text: e.headline }) : el("span", { text: e.headline }),
        el("div", { class: "muted small", text: `${e.source} · ${e.published_date} · ${e.catalyst_type} · ${e.sentiment}` }),
        e.why ? el("div", { class: "small", text: e.why }) : null);
    });
    const m = p.recent_move_pct || {};
    return el("article", { class: `card pred ${dir.toLowerCase()}` },
      el("div", { class: "row" },
        el("span", { class: "ticker", text: p.ticker }),
        el("span", { class: `dir ${dir.toLowerCase()}`, text: `${arrow} ${dir}` }),
        el("span", { class: "tag", text: p.horizon }),
        (p.signals || []).filter((s) => SIGNALS[s]).map((s) => el("span", { class: `tag sig ${s}`, text: SIGNALS[s] }))),
      p.company && p.company !== p.ticker ? el("div", { class: "muted small", text: `${p.company} · ${p.sector}` }) : null,
      confBar(p.confidence, dir),
      el("div", { class: "muted small", text: `Price ${p.price == null ? "n/a" : p.price.toFixed(2)} · 1d ${pct(m["1d"])} · 5d ${pct(m["5d"])} · 1m ${pct(m["1m"])}` }),
      p.next_earnings ? el("div", { class: "muted small", text: `Next earnings ${p.next_earnings}` }) : null,
      (p.signal_notes || []).map((n) => el("p", { class: "small note", text: n })),
      p.neutral_reason ? el("p", { class: "small note", text: `Neutral because ${p.neutral_reason}.` }) : null,
      p.thesis ? el("p", { text: p.thesis }) : null,
      ev.length ? el("details", { open: dir !== "NEUTRAL" ? "" : null },
        el("summary", { text: `Evidence (${ev.length})` }), el("ul", { class: "evidence" }, ev)) : null,
      p.bear_case ? el("details", {}, el("summary", { text: "Bear case" }), el("p", { text: p.bear_case })) : null,
      p.invalidation ? el("details", {}, el("summary", { text: "What would invalidate this" }), el("p", { text: p.invalidation })) : null);
  }

  function listBlock(title, items) {
    if (!items || !items.length) return null;
    return el("div", {}, el("h3", { text: title }), el("ul", { class: "plain" }, items.map((t) => el("li", { text: t }))));
  }

  async function renderReport(id) {
    const rep = await getJSON(`data/reports/${encodeURIComponent(id)}.json`);
    document.title = `${rep.topic} · ${rep.date}`;
    app.replaceChildren();
    app.append(el("a", { href: "#/", class: "back", text: "‹ All reports" }));
    app.append(el("h1", { text: rep.topic }),
      el("p", { class: "muted small", text: `${fmtDate(rep.date)} · last ${rep.lookback_days} days of news · ${rep.stats.items_used} sources${rep.dry_run ? " · MOCK DATA" : ""}` }));
    if (rep.market_context) app.append(el("p", { text: rep.market_context }));

    const s = rep.summary;
    const sumCard = el("section", { class: "card summary" }, el("h2", { text: "Summary" }),
      el("div", { class: "two" },
        el("div", {}, el("h3", { class: "up-text", text: "▲ Top UP" }),
          s.top_up.length ? el("ol", {}, s.top_up.map((p) => el("li", {}, el("strong", { text: p.ticker }), ` ${p.confidence}/100 · ${p.horizon}`))) : el("p", { class: "muted small", text: "None cleared the bar." })),
        el("div", {}, el("h3", { class: "down-text", text: "▼ Top DOWN" }),
          s.top_down.length ? el("ol", {}, s.top_down.map((p) => el("li", {}, el("strong", { text: p.ticker }), ` ${p.confidence}/100 · ${p.horizon}`))) : el("p", { class: "muted small", text: "None cleared the bar." }))),
      listBlock("Key risks", s.key_risks),
      listBlock("What to watch next", s.watch_next),
      s.upcoming_earnings && s.upcoming_earnings.length
        ? listBlock("Upcoming earnings", s.upcoming_earnings.map((e) => `${e.ticker} · ${fmtDate(e.date)}`)) : null);
    app.append(sumCard);

    const preds = rep.predictions || [];
    for (const [dir, title] of [["UP", "UP outlooks"], ["DOWN", "DOWN outlooks"], ["NEUTRAL", "Neutral / not enough evidence"]]) {
      const group = preds.filter((p) => p.direction === dir);
      if (!group.length) continue;
      app.append(el("h2", { class: "section-title", text: `${title} (${group.length})` }));
      group.forEach((p) => app.append(predictionCard(p)));
    }
    app.append(hitRateChart(rep.track_record));
    const u = rep.run_meta && rep.run_meta.usage;
    if (u) app.append(el("p", { class: "muted small", text: `Run cost estimate $${u.est_cost_usd.toFixed(2)} (cap $${u.cap_usd.toFixed(2)}) · ${u.input_tokens + u.output_tokens} tokens · model ${rep.run_meta.model}` }));
    window.scrollTo(0, 0);
  }

  // ---------- router ----------
  async function route() {
    const m = location.hash.match(/^#\/r\/(.+)$/);
    try {
      if (m) await renderReport(decodeURIComponent(m[1]));
      else await renderList();
    } catch (err) {
      app.replaceChildren(el("div", { class: "card" },
        el("p", { text: "Could not load this page. If you are offline, open it once while online so it can be saved." }),
        el("p", { class: "muted small", text: String(err.message || err) }),
        el("a", { href: "#/", text: "Back to reports" })));
    }
  }
  window.addEventListener("hashchange", route);
  route();

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => navigator.serviceWorker.register("sw.js").catch(() => {}));
  }
})();
