"""Market Studio widgets use the native Markets data and widget definitions."""
from copy import deepcopy

from dashhub import i18n
from dashhub.api import Plugin


class MarketStudio(Plugin):
    id = "marketstudio"
    name = "marketstudio.name"
    description = "marketstudio.description"
    icon = "coin"
    credits = (("Financial Modeling Prep", "https://financialmodelingprep.com/"),)
    scope = "network"
    reads = ("markets",)
    on_demand = True
    setup_help = "marketstudio.setup_help"

    def __init__(self, host, folder):
        super().__init__(host, folder)
        self.markets = host.plugins["markets"]

    @property
    def widgets(self):
        locale = self.markets.folder / "locales"
        return [
            {**i18n.translate_widget(deepcopy(widget), locale), "type": "marketstudio.watch"}
            for widget in self.markets.widgets
            if widget["type"] == "markets.watch"
        ]

    @property
    def presets(self):
        locale = self.markets.folder / "locales"
        presets = [
            i18n.translate_widget(deepcopy(preset), locale)
            for preset in self.markets.presets
            if preset["widget"]["type"] == "markets.watch"
        ]
        for preset in presets:
            preset["widget"]["type"] = "marketstudio.watch"
        return presets

    async def start(self):
        self.native_deck_widgets = self.markets.deck_widgets
        self.markets.deck_widgets = self.market_widgets
        self.publish({"source": "markets"})
        self.markets.refresh()

    def market_widgets(self, *types):
        yield from self.native_deck_widgets(*types)
        if not types or "watch" in types or "markets.watch" in types:
            for widget in self.deck_widgets("watch"):
                yield {**widget, "type": "markets.watch"}

    async def stop(self):
        if self.markets.deck_widgets == self.market_widgets:
            self.markets.deck_widgets = self.native_deck_widgets
            self.markets.refresh()

    def status(self):
        if not self.host.enabled(self.markets):
            return self.t("marketstudio.turn_it_on")
        if self.markets.id in self.host.running:
            return self.markets.status()
        return None
