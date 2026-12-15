import json
import re
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import httpx

from app.catalogue import CATALOGUE

API = "https://prices.azure.com/api/retail/prices"


def meter(retail: str, unit: str, sku: str, product: str, arm: str = "", name: str = "") -> dict[str, Any]:
    return {
        "currencyCode": "EUR",
        "retailPrice": Decimal(retail),
        "unitPrice": Decimal(retail),
        "armRegionName": "northeurope",
        "location": "EU North",
        "meterName": name or sku,
        "productName": product,
        "skuName": sku,
        "serviceName": "",
        "unitOfMeasure": unit,
        "type": "Consumption",
        "isPrimaryMeterRegion": True,
        "armSkuName": arm,
    }


APP_LINUX, APP_WINDOWS = "Azure App Service Basic Plan - Linux", "Azure App Service Basic Plan"
NCAS, NCADS = "Virtual Machines NCasT4_v3 Series", "Virtual Machines NCads A100 v4 Series"
PAGES: dict[str, list[list[dict[str, Any]]]] = {
    "B1": [[meter("0.025", "1 Hour", "B1", APP_WINDOWS)], [meter("0.017", "1 Hour", "B1", APP_LINUX)]],
    "B2": [[meter("0.034", "1 Hour", "B2", APP_LINUX), meter("0.05", "1 Hour", "B2", APP_WINDOWS)]],
    "P1v3": [[meter("0.142466", "1 Hour", "P1 v3", "Azure App Service Premium v3 Plan - Linux")]],
    "Basic": [[meter("0.1479", "1/Day", "B", "SQL Database Single Basic", name="B DTUs")]],
    "S0": [[meter("0.4537", "1/Day", "S0", "SQL Database Single Standard", name="S0 DTUs")]],
    "S2": [[meter("2.2685", "1/Day", "S2", "SQL Database Single Standard", name="S2 DTUs")]],
    "NC4as_T4_v3": [
        [
            meter("0.4863", "1 Hour", "NC4as T4 v3", NCAS, "Standard_NC4as_T4_v3"),
            meter("0.66", "1 Hour", "NC4as T4 v3", NCAS + " Windows", "Standard_NC4as_T4_v3"),
            meter("0.1", "1 Hour", "NC4as T4 v3 Spot", NCAS, "Standard_NC4as_T4_v3"),
        ],
        [meter("0.2", "1 Hour", "NC4as T4 v3 Low Priority", NCAS, "Standard_NC4as_T4_v3")],
    ],
    "NC24ads_A100_v4": [[meter("3.383562", "1 Hour", "NC24ads A100 v4", NCADS, "Standard_NC24ads_A100_v4")]],
}
SIZE_OF = {item.price_names[0]: item.size for item in CATALOGUE}


class FakePriceList:
    def __init__(self, pages: dict[str, list[list[dict[str, Any]]]] | None = None) -> None:
        self.pages, self.down, self.calls, self.filters = pages or PAGES, False, 0, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.down:
            return httpx.Response(503, text="Service Unavailable")
        params = request.url.params
        assert request.url.host == "prices.azure.com" and params["currencyCode"] == "EUR"
        query = params["$filter"]
        self.filters.append(query)
        size = SIZE_OF[re.findall(r"skuName eq '([^']*)'", query)[0]]
        pages, page = self.pages.get(size, [[]]), int(params.get("$skip", "0")) // 1000
        more = page + 1 < len(pages)
        link = f"{API.replace('.com', '.com:443')}?currencyCode=EUR&$filter={quote(query)}&$skip={1000 * (page + 1)}"
        body = {
            "BillingCurrency": "EUR",
            "CustomerEntityId": "Default",
            "CustomerEntityType": "Retail",
            "Items": pages[page],
            "NextPageLink": link if more else None,
            "Count": len(pages[page]),
        }
        content = json.dumps(body, default=float)
        return httpx.Response(200, content=content, headers={"content-type": "application/json"})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))
