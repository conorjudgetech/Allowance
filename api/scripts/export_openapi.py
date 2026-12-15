import json
from pathlib import Path

from app.config import Settings
from app.main import create_app

OUT = Path(__file__).parents[1] / "openapi.json"

if __name__ == "__main__":
    spec = create_app(Settings()).openapi()
    OUT.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {OUT.name}: {sum(len(ops) for ops in spec['paths'].values())} operations")
