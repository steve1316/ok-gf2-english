from pathlib import Path

import ok

from src.config import config

if __name__ == "__main__":
    config = config
    config["debug"] = True
    # The bridge answers only while the `Enable MCP Server` switch is on, so a debug run starts with it on.
    config["mcp"] = {**(config.get("mcp") or {}), "enabled": True, "artifact_directory": str(Path(__file__).parent / "logs" / "mcp")}
    ok = ok.OK(config)
    ok.start()
