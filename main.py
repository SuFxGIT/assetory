"""Entry point — serves the web UI with uvicorn."""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "src.app:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8080")),
        log_level=os.environ.get("LOG_LEVEL", "info").lower(),
        access_log=False,
    )
