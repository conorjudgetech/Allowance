from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    kind: str
    size: str
    label: str
    specs: str
    azure: str
    tier: str
    price_names: tuple[str, ...]


CATALOGUE: tuple[Item, ...] = (
    Item("server", "B1", "Small server", "1 core, 1.75 GB", "App Service plan, Linux, B1", "Basic", ("B1",)),
    Item("server", "B2", "Medium server", "2 cores, 3.5 GB", "App Service plan, Linux, B2", "Basic", ("B2",)),
    Item(
        "server",
        "P1v3",
        "Large server",
        "2 cores, 8 GB",
        "App Service plan, Linux, P1v3",
        "PremiumV3",
        ("P1v3", "P1 v3"),
    ),
    Item("database", "Basic", "Small database", "5 DTUs, 2 GB", "Azure SQL Database, Basic", "Basic", ("Basic", "B")),
    Item("database", "S0", "Database", "10 DTUs, 250 GB", "Azure SQL Database, Standard S0", "Standard", ("S0",)),
    Item("database", "S2", "Large database", "50 DTUs, 250 GB", "Azure SQL Database, Standard S2", "Standard", ("S2",)),
    Item(
        "gpu",
        "NC4as_T4_v3",
        "GPU machine",
        "4 cores, 1 T4 GPU",
        "VM Standard_NC4as_T4_v3",
        "Standard",
        ("Standard_NC4as_T4_v3", "NC4as T4 v3"),
    ),
    Item(
        "gpu",
        "NC24ads_A100_v4",
        "Large GPU machine",
        "24 cores, 1 A100 GPU",
        "VM Standard_NC24ads_A100_v4",
        "Standard",
        ("Standard_NC24ads_A100_v4", "NC24ads A100 v4"),
    ),
)
SERVICE = {"server": "Azure App Service", "database": "SQL Database", "gpu": "Virtual Machines"}
WORD = {"server": "server", "database": "database", "gpu": "GPU machine"}


def find(kind: str, size: str) -> Item | None:
    return next((i for i in CATALOGUE if (i.kind, i.size) == (kind, size)), None)


def smaller(item: Item) -> list[Item]:
    same = [i for i in CATALOGUE if i.kind == item.kind]
    return same[: same.index(item)][::-1]


def sizes(kind: str) -> str:
    return ", ".join(i.size for i in CATALOGUE if i.kind == kind)


def label(kind: str, size: str) -> str:
    item = find(kind, size)
    return item.label if item else size
