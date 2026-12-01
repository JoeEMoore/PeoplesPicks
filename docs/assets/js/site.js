(() => {
  const root = document.body.dataset.root || "";
  const page = document.body.dataset.page || "";

  const money = (v) => {
    if (v == null || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    const sign = n > 0 ? "+" : "";
    return `${sign}$${n.toFixed(2)}`;
  };
  const pct = (v) => {
    if (v == null || Number.isNaN(Number(v))) return "—";
    return `${(Number(v) * 100).toFixed(1)}%`;
  };
  const pnlClass = (v) => (Number(v) >= 0 ? "pos" : "neg");

  async function loadJSON(rel) {
    const res = await fetch(`${root}data/${rel}`);
    if (!res.ok) throw new Error(`Failed to load ${rel}: ${res.status}`);
    return res.json();
  }

  function activateNav() {
    document.querySelectorAll("[data-nav]").forEach((a) => {
      if (a.getAttribute("data-nav") === page) a.setAttribute("aria-current", "page");
    });
    const toggle = document.querySelector(".nav-toggle");
    const nav = document.getElementById("site-nav");
    if (toggle && nav) {
      toggle.addEventListener("click", () => {
        const open = nav.classList.toggle("open");
        toggle.setAttribute("aria-expanded", String(open));
      });
    }
  }

  function fillTable(table, headers, rows) {
    const thead = `<thead><tr>${headers
      .map((h) => `<th class="${h.num ? "num" : ""}">${h.label}</th>`)
      .join("")}</tr></thead>`;
    const body = rows
      .map((cells) => {
        return `<tr>${cells
          .map((c, i) => {
            const h = headers[i];
            const cls = [h.num ? "num" : "", c.cls || ""].filter(Boolean).join(" ");
            const title = c.title ? ` title="${c.title}"` : "";
            return `<td class="${cls}"${title}>${c.html ?? c.text ?? ""}</td>`;
          })
          .join("")}</tr>`;
      })
      .join("");
    table.innerHTML = `${thead}<tbody>${body}</tbody>`;
  }

  function chartDefaults() {
    if (!window.Chart) return;
    Chart.defaults.font.family = '"Source Sans 3", sans-serif';
    Chart.defaults.color = "#2c3e38";
  }

  async function mountHome(meta) {
    const strip = document.getElementById("season-strip");
    if (strip) {
      const seasons = await loadJSON("seasons.json");
      const pills = (meta.past_seasons || []).map((y) => {
        const rows = seasons[String(y)]?.strategies || [];
        const best = [...rows].sort(
          (a, b) => Number(b.total_pnl_usd || 0) - Number(a.total_pnl_usd || 0)
        )[0];
        return `<a class="pill" href="${root}seasons/${y}.html">${y}<em>${money(
          best?.total_pnl_usd
        )}</em></a>`;
      });
      pills.push(
        `<a class="pill" href="${root}current/index.html">2026 to-date<em>live</em></a>`
      );
      strip.innerHTML = pills.join("");
    }
    const charts = document.getElementById("home-charts");
    if (charts && meta.charts_2025) {
      charts.innerHTML = meta.charts_2025
        .slice(0, 6)
        .map((rel) => {
          const name = rel.split("/").pop();
          return `<figure><img src="${root}${rel}" alt="${name}" loading="lazy" /><figcaption>${name}</figcaption></figure>`;
        })
        .join("");
    }
  }

  async function mountSeason() {
    const table = document.getElementById("season-table");
    if (!table) return;
    const season = table.dataset.season;
    const seasons = await loadJSON("seasons.json");
    const meta = await loadJSON("meta.json");
    const rows = seasons[String(season)]?.strategies || [];
    const colorOf = Object.fromEntries(meta.strategies.map((s) => [s.id, s.color]));
    const labelOf = Object.fromEntries(meta.strategies.map((s) => [s.id, s.label]));
    fillTable(
      table,
      [
        { label: "Strategy" },
        { label: "Bets", num: true },
        { label: "Hit", num: true },
        { label: "P&L", num: true },
      ],
      rows.map((r) => [
        {
          html: `<a href="${root}strategies/${r.strategy}.html" title="${r.strategy}">${
            labelOf[r.strategy] || r.strategy
          }</a>`,
        },
        { text: String(r.decided ?? "—") },
        { text: pct(r.hit_rate) },
        { text: money(r.total_pnl_usd), cls: pnlClass(r.total_pnl_usd) },
      ])
    );
    const canvas = document.getElementById("season-pnl-chart");
    if (canvas && window.Chart) {
      new Chart(canvas, {
        type: "bar",
        data: {
          labels: rows.map((r) => labelOf[r.strategy] || r.strategy),
          datasets: [
            {
              label: "PnL ($)",
              data: rows.map((r) => Number(r.total_pnl_usd || 0)),
              backgroundColor: rows.map((r) => colorOf[r.strategy] || "#0d7377"),
            },
          ],
        },
        options: {
          responsive: true,
          plugins: { legend: { display: false } },
          scales: { y: { title: { display: true, text: "USD" } } },
        },
      });
    }
    const chartWrap = document.getElementById("season-charts");
    if (chartWrap && String(season) === "2025") {
      chartWrap.innerHTML = (meta.charts_2025 || [])
        .map(
          (rel) =>
            `<figure><img src="${root}${rel}" alt="" loading="lazy" /><figcaption>${rel
              .split("/")
              .pop()}</figcaption></figure>`
        )
        .join("");
    }
  }

  async function mountCurrent() {
    const table = document.getElementById("current-table");
    if (!table) return;
    const data = await loadJSON("current.json");
    const meta = await loadJSON("meta.json");
    const labelOf = Object.fromEntries(meta.strategies.map((s) => [s.id, s.label]));
    fillTable(
      table,
      [
        { label: "Strategy" },
        { label: "Window" },
        { label: "Bets", num: true },
        { label: "Hit", num: true },
        { label: "P&L", num: true },
      ],
      (data.strategies || []).map((r) => [
        {
          html: `<a href="${root}strategies/${r.strategy}.html">${
            labelOf[r.strategy] || r.strategy
          }</a>`,
        },
        { text: r.window || "2026_to_date" },
        { text: String(r.decided ?? "—") },
        { text: pct(r.hit_rate) },
        { text: money(r.total_pnl_usd), cls: pnlClass(r.total_pnl_usd) },
      ])
    );
  }

  async function mountStrategiesIndex() {
    const wrap = document.getElementById("strategy-catalog");
    if (!wrap) return;
    const meta = await loadJSON("meta.json");
    wrap.innerHTML = meta.strategies
      .map(
        (s) =>
          `<a href="${s.id}.html"><strong>${s.label}</strong><span><code>${s.id}</code></span></a>`
      )
      .join("");
  }

  async function mountStrategyDetail() {
    const table = document.getElementById("strategy-seasons");
    if (!table) return;
    const id = table.dataset.strategy;
    const all = await loadJSON("strategies.json");
    const s = all[id];
    if (!s) return;
    fillTable(
      table,
      [
        { label: "Season" },
        { label: "Bets", num: true },
        { label: "W-L", num: true },
        { label: "Hit", num: true },
        { label: "P&L", num: true },
      ],
      (s.seasons || []).map((r) => [
        {
          html: `<a href="${root}seasons/${r.season}.html">${r.season}</a>`,
        },
        { text: String(r.decided ?? "—") },
        { text: `${r.wins ?? 0}-${r.losses ?? 0}` },
        { text: pct(r.hit_rate) },
        { text: money(r.total_pnl_usd), cls: pnlClass(r.total_pnl_usd) },
      ])
    );
    const pnlCanvas = document.getElementById("strategy-pnl-chart");
    if (pnlCanvas && window.Chart) {
      new Chart(pnlCanvas, {
        type: "bar",
        data: {
          labels: (s.seasons || []).map((r) => String(r.season)),
          datasets: [
            {
              label: "PnL",
              data: (s.seasons || []).map((r) => Number(r.total_pnl_usd || 0)),
              backgroundColor: s.color || "#0d7377",
            },
          ],
        },
        options: { plugins: { legend: { display: false } } },
      });
    }
    const vizWrap = document.getElementById("strategy-viz-wrap");
    const viz = s.viz_2025;
    if (vizWrap && viz) {
      vizWrap.hidden = false;
      if (window.Chart) {
        new Chart(document.getElementById("strategy-equity-chart"), {
          type: "line",
          data: {
            labels: (viz.equity || []).map((p) => p.date),
            datasets: [
              {
                label: "Equity",
                data: (viz.equity || []).map((p) => p.equity),
                borderColor: s.color || "#0d7377",
                tension: 0.2,
                pointRadius: 0,
              },
            ],
          },
          options: { plugins: { legend: { display: false } } },
        });
        const fd = viz.fd || {};
        new Chart(document.getElementById("strategy-fd-chart"), {
          type: "bar",
          data: {
            labels: Object.keys(fd),
            datasets: [
              {
                label: "PnL",
                data: Object.values(fd).map((v) => v.pnl),
                backgroundColor: ["#0d7377", "#e76f51", "#e9c46a"],
              },
            ],
          },
          options: { plugins: { legend: { display: false } } },
        });
        const kinds = viz.by_kind || {};
        new Chart(document.getElementById("strategy-kind-chart"), {
          type: "bar",
          data: {
            labels: Object.keys(kinds),
            datasets: [
              {
                label: "PnL",
                data: Object.values(kinds).map((v) => v.pnl),
                backgroundColor: s.color || "#264653",
              },
            ],
          },
          options: { plugins: { legend: { display: false } } },
        });
      }
    }
  }

  async function mountSearch() {
    const data = await loadJSON("search.json");
    const cfg = document.getElementById("astar-config");
    if (cfg) cfg.textContent = JSON.stringify(data.best?.config || {}, null, 2);
    const table = document.getElementById("astar-metrics");
    if (table) {
      const best = data.best || {};
      fillTable(
        table,
        [
          { label: "Split" },
          { label: "PnL", num: true },
          { label: "Bets", num: true },
          { label: "Notes" },
        ],
        [
          [
            { text: `Train ${((data.train_seasons || []).join(", "))}` },
            { text: money(best.train_pnl), cls: pnlClass(best.train_pnl) },
            { text: String(best.decided ?? "—") },
            { text: `max DD ${money(best.max_dd)}` },
          ],
          [
            { text: `Search holdout ${data.search_holdout_season}` },
            { text: money(best.holdout_pnl), cls: pnlClass(best.holdout_pnl) },
            { text: String(best.holdout_decided ?? "—") },
            { text: "Used only for h" },
          ],
          [
            { text: "Blind 2026 W1–W4" },
            {
              text: money(data.blind_holdout?.astar_best?.pnl),
              cls: pnlClass(data.blind_holdout?.astar_best?.pnl),
            },
            { text: String(data.blind_holdout?.astar_best?.decided ?? "—") },
            { text: "Never used in search h" },
          ],
        ]
      );
    }
    const disclaimer = document.getElementById("astar-disclaimer");
    if (disclaimer) {
      disclaimer.textContent =
        data.registry_note ||
        "Do not register reddit_consensus_astar unless blind metrics are acceptable.";
    }
    const canvas = document.getElementById("astar-split-chart");
    if (canvas && window.Chart) {
      const best = data.best || {};
      new Chart(canvas, {
        type: "bar",
        data: {
          labels: ["Train", "Search holdout", "Blind W1–W4"],
          datasets: [
            {
              label: "PnL",
              data: [
                Number(best.train_pnl || 0),
                Number(best.holdout_pnl || 0),
                Number(data.blind_holdout?.astar_best?.pnl || 0),
              ],
              backgroundColor: ["#0d7377", "#2a9d8f", "#e76f51"],
            },
          ],
        },
        options: { plugins: { legend: { display: false } } },
      });
    }
  }

  async function mountHoldout() {
    const data = await loadJSON("holdout.json");
    const table = document.getElementById("holdout-table");
    const baselines = data.baselines || {};
    const rows = [
      ["A* best (parametric)", data.astar_best],
      ["reddit_consensus", baselines.reddit_consensus],
      ["reddit_consensus_no_big_fav", baselines.reddit_consensus_no_big_fav],
      ["reddit_consensus_no_extremes", baselines.reddit_consensus_no_extremes],
    ].filter(([, v]) => v);
    if (table) {
      fillTable(
        table,
        [
          { label: "Strategy" },
          { label: "Bets", num: true },
          { label: "Hit", num: true },
          { label: "P&L", num: true },
        ],
        rows.map(([name, r]) => [
          { text: name, title: name },
          { text: String(r.decided ?? "—") },
          { text: pct(r.hit_rate) },
          { text: money(r.pnl ?? r.total_pnl_usd), cls: pnlClass(r.pnl ?? r.total_pnl_usd) },
        ])
      );
    }
    const canvas = document.getElementById("holdout-chart");
    if (canvas && window.Chart) {
      new Chart(canvas, {
        type: "bar",
        data: {
          labels: rows.map(([n]) => n),
          datasets: [
            {
              label: "PnL",
              data: rows.map(([, r]) => Number(r.pnl ?? r.total_pnl_usd || 0)),
              backgroundColor: ["#0d7377", "#264653", "#2a9d8f", "#e76f51"],
            },
          ],
        },
        options: { plugins: { legend: { display: false } } },
      });
    }
  }

  async function boot() {
    activateNav();
    chartDefaults();
    try {
      const meta = await loadJSON("meta.json");
      if (page === "home") await mountHome(meta);
      if (page === "seasons") await mountSeason();
      if (page === "current") await mountCurrent();
      if (page === "strategies") {
        if (document.getElementById("strategy-catalog")) await mountStrategiesIndex();
        if (document.getElementById("strategy-seasons")) await mountStrategyDetail();
      }
      if (page === "search") await mountSearch();
      if (page === "holdout") await mountHoldout();
    } catch (err) {
      console.error(err);
      const main = document.querySelector(".site-main");
      if (main) {
        const note = document.createElement("p");
        note.className = "fineprint";
        note.textContent = `Data load error: ${err.message}. If opening via file://, serve docs/ over HTTP.`;
        main.prepend(note);
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
