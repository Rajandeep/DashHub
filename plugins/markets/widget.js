const { html, live: state = window.DashHub.state, registerWidget, Icon, Empty, t, locale } = window.DashHub;

function money(value, currency) {
  if (value == null) return "…";
  const digits = Math.abs(value) >= 1000 ? 0 : Math.abs(value) >= 1 ? 2 : 6;
  try {
    return value.toLocaleString(locale(), { style: "currency", currency, maximumFractionDigits: digits, minimumFractionDigits: Math.min(digits, 2) });
  } catch {
    return `${value.toLocaleString(locale(), { maximumFractionDigits: digits })} ${currency}`;
  }
}

const percent = (n) => (Math.abs(n) / 100).toLocaleString(locale(), { style: "percent", maximumFractionDigits: 2, minimumFractionDigits: 1 });

function spark(points, h) {
  const values = points.map((p) => p.price);
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  return values.map((v, i) => `${((i / (values.length - 1)) * 100).toFixed(2)},${(h - 1 - ((v - low) / span) * (h - 3)).toFixed(2)}`).join(" ");
}

function Spark({ a, h, cls }) {
  if ((a.chart ?? []).length < 2) return null;
  const line = spark(a.chart, h);
  return html`
    <svg class=${cls} viewBox=${`0 0 100 ${h}`} preserveAspectRatio="none" role="img" aria-label=${t("markets.price_over_time", { name: a.name })}>
      <polygon class="graph-area" points=${`0,${h} ${line} 100,${h}`} />
      <polyline class="graph-line" points=${line} />
    </svg>`;
}

function Change({ a }) {
  if (a.change == null) return null;
  const up = a.change >= 0;
  return html`<span class=${`stat-delta mkt-delta ${up ? "mkt-up" : "mkt-down"}`} title=${t(a.session ? "markets.previous_close_change" : "markets.over_24_hours")}>
    <${Icon} name=${up ? "arrow-up" : "arrow-down"} size=${14} />${percent(a.change)}</span>`;
}

function Missing({ pick, s }) {
  if (pick.value.startsWith("stock:") && s.stocks_need_key) return t(s.stock_provider === "alpaca" ? "markets.alpaca_needs_key" : "markets.needs_a_key");
  return s.problem ?? "…";
}

function sessionLabel(a) {
  if (!a.session) return "";
  const stamp = new Date(a.quote_time * 1000).toLocaleString(locale(), { weekday: "short", hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
  return `${t(`markets.session_${a.session}`)} · ${t(a.feed === "iex" ? "markets.iex" : a.delayed ? (a.quote_exact ? "markets.sip_delayed" : "markets.delayed") : (a.quote_exact ? "markets.sip_live" : "markets.realtime"))} · ${stamp} ET`;
}

function ExtendedChange({ a }) {
  if (a.extended_change == null || a.regular_price == null) return null;
  const delta = `${a.extended_change >= 0 ? "+" : "−"}${percent(a.extended_change)}`;
  return html`<span class="mkt-extended-change">${t("markets.regular_close")} ${money(a.regular_price, a.currency)} · <b>${delta}</b></span>`;
}

function One({ pick, a, s }) {
  return html`
    <div class=${`stat mkt-one${a?.session ? " mkt-extended" : ""}`}>
      <span class="value-head"><${Icon} name=${pick.value.startsWith("stock:") ? "chart" : "coin"} size=${18} />
        <span>${a ? a.name === a.symbol ? pick.label || a.symbol : `${a.name} · ${a.symbol}` : pick.label}</span></span>
      ${a ? html`<span class="stat-line"><span class="stat-value" data-fit>${money(a.price, a.currency)}</span><${Change} a=${a} /></span>
          ${a.session && html`<div class="mkt-session-lines"><span class="mkt-session">${sessionLabel(a)}</span><${ExtendedChange} a=${a} /></div>`}
          <${Spark} a=${a} h=${24} cls="stat-spark" />`
        : html`<span class="mkt-wait">${Missing({ pick, s })}</span>`}
    </div>`;
}

function Watch({ w }) {
  const s = state.value.markets;
  const picks = (w.assets ?? []).filter((p) => p?.value);
  if (!s) return html`<${Empty} icon="coin" title=${t("markets.name")} hint=${t("markets.turn_it_on")} />`;
  if (!picks.length) return html`<${Empty} icon="coin" title=${t("markets.nothing_to_follow")} hint=${t("markets.pick_assets")} />`;
  const all = Object.values(s.assets ?? {});
  const find = (p) => all.find((a) => a.value === p.value);
  if (picks.length === 1) return html`<${One} pick=${picks[0]} a=${find(picks[0])} s=${s} />`;
  return html`
    <ul class="mkt-list" data-noswipe>
      ${picks.map((p) => {
        const a = find(p);
        return html`
          <li key=${p.value} class=${`mkt-row${a?.session ? " mkt-row-extended" : ""}`}>
            <span class="mkt-name"><b data-fit="0.8">${a?.symbol ?? p.label}</b><span>${a?.name ?? ""}</span>${a?.session && html`<span class="mkt-session">${sessionLabel(a)}</span>`}</span>
            ${a ? html`<${Spark} a=${a} h=${20} cls="mkt-spark" />
                <span class="mkt-price-block"><span class="mkt-price" data-fit>${money(a.price, a.currency)}</span>${a.session && html`<${ExtendedChange} a=${a}/>`}</span>
                <${Change} a=${a} />`
              : html`<span class="mkt-wait">${Missing({ pick: p, s })}</span>`}
          </li>`;
      })}
    </ul>`;
}

registerWidget("markets.watch", Watch);
