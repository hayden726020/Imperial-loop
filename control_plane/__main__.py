import os

import uvicorn

from .api import create_app


def main() -> None:
    host = os.environ.get("IMPERIAL_HOST", "127.0.0.1")
    port = int(os.environ.get("IMPERIAL_PORT", "8765"))
    uvicorn.run(create_app(), host=host, port=port)


if __name__ == "__main__":
    main()