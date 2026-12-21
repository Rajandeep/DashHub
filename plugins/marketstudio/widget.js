const { h, hooks, registerWidget, widgetFor, Empty, t } = window.DashHub;
const { useEffect, useRef, useState } = hooks;

const logoCache = new Map();
let nextScope = 0;

function stockSymbol(pick) {
  return /^stock:([A-Z0-9][A-Z0-9./-]{0,19})$/i.exec(pick.value)?.[1].toUpperCase();
}

function loadLogo(symbol) {
  if (!logoCache.has(symbol)) {
    const url = `https://images.financialmodelingprep.com/symbol/${encodeURIComponent(symbol)}.png`;
    logoCache.set(symbol, new Promise((resolve) => {
      const image = new Image();
      image.onload = () => resolve(url);
      image.onerror = () => resolve(null);
      image.src = url;
    }));
  }
  return logoCache.get(symbol);
}

function useLogos(symbols) {
  const [logos, setLogos] = useState({});
  const key = symbols.filter(Boolean).join(",");

  useEffect(() => {
    let active = true;
    for (const symbol of new Set(key.split(",").filter(Boolean))) {
      loadLogo(symbol).then((url) => {
        if (active && url) setLogos((current) => ({ ...current, [symbol]: url }));
      });
    }
    return () => { active = false; };
  }, [key]);

  return logos;
}

function MarketPrices(props) {
  const Native = widgetFor("markets.watch");
  const picks = (props.w.assets ?? []).filter((pick) => pick?.value);
  const symbols = picks.map(stockSymbol);
  const logos = useLogos(symbols);
  const scope = useRef(null);
  if (scope.current === null) scope.current = ++nextScope;

  if (!Native) {
    return h(Empty, { icon: "coin", title: t("marketstudio.name"), hint: t("marketstudio.turn_it_on") });
  }

  const singleLogo = symbols.length === 1 ? logos[symbols[0]] : null;
  const rowRules = symbols.length > 1 ? symbols.map((symbol, index) => {
    if (!logos[symbol]) return "";
    return `[data-marketstudio="${scope.current}"] .mkt-row:nth-child(${index + 1}) .mkt-name {
      --marketstudio-logo: url("${logos[symbol]}");
      --marketstudio-logo-content: "";
      --marketstudio-logo-offset: calc(30px * var(--ts, 1));
    }`;
  }).join("\n") : "";

  return h("div", {
    class: `marketstudio-prices${singleLogo ? " marketstudio-has-logo" : ""}`,
    "data-marketstudio": scope.current,
    style: singleLogo ? {
      "--marketstudio-logo": `url("${singleLogo}")`,
      "--marketstudio-logo-content": '""',
    } : undefined,
  },
    h(Native, { ...props, w: { ...props.w, type: "markets.watch" } }),
    rowRules && h("style", null, rowRules)
  );
}

registerWidget("marketstudio.watch", MarketPrices);
