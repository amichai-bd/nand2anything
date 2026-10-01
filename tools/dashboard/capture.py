"""Headless smoke and SVG capture; artifacts stay under workdir/dashboard."""

import asyncio
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True


async def main():
    from app import Dashboard
    from dashboard import parser, resolve_options

    options = resolve_options(parser().parse_args())
    app = Dashboard(options)
    output = Path("workdir/dashboard")
    output.mkdir(parents=True, exist_ok=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        prefix = "demo" if options.demo else "live"
        (output / f"{prefix}.svg").write_text(app.export_screenshot())
        # Summary only: no raw local telemetry records or issue descriptions.
        (output / f"{prefix}-smoke.json").write_text(
            json.dumps(
                {
                    "generation": app.generation,
                    "errors": app.errors,
                    "sources": list(app.sources),
                    "git": {
                        k: app.sources.get("git", {}).get(k)
                        for k in ("commits", "files", "loc")
                    },
                    "github": app.sources.get("github", {}).get("coverage"),
                },
                indent=2,
            )
        )
        if app.errors:
            raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
