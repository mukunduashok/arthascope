"""Dev helper: print the API's OpenAPI schema (the frontend generates its types from it).

Usage: ARTHASCOPE_ENCRYPTION_KEY=unused ARTHASCOPE_DATABASE_URL=unused \
    uv run python -m scripts.export_openapi > openapi.json
"""

import json

from app.main import app

if __name__ == "__main__":
    print(json.dumps(app.openapi(), indent=1))
