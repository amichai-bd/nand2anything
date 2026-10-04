#!/usr/bin/env python3
"""Offline trace-driven cache model: replay a trace, estimate M9K cost.

Commands:
  info    --trace T                         record counts by op and markers
  replay  --trace T --config C.json [--output O.json]
                                            replay one system configuration
  m9k     --size S --ways W --line L [--read-only]
                                            Intel M9K estimate for one cache

The trace format is documented in cache_trace.py; the configuration schema,
policies and outputs in wiki/tools/cache-model/SPEC.md.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cache_sim import CacheConfig, MemoryConfig, Region, System, cache_m9k  # noqa: E402
from cache_trace import OP_NAMES, read_trace  # noqa: E402


def system_from_config(config: dict) -> System:
    """Build a System from the documented JSON configuration object."""
    unknown = set(config) - {"name", "dcache", "icache", "memory", "regions", "uncached"}
    if unknown:
        raise ValueError(f"unknown configuration keys: {sorted(unknown)}")
    return System(
        CacheConfig.from_dict(config["dcache"]),
        MemoryConfig.from_dict(config["memory"]),
        CacheConfig.from_dict(config["icache"]) if config.get("icache") else None,
        [Region.from_dict(region) for region in config.get("regions", [])],
        [(int(lo), int(hi)) for lo, hi in config.get("uncached", [])],
    )


def replay(trace: Path, config: dict) -> dict:
    system = system_from_config(config)
    windows = system.replay(read_trace(trace))
    return {"name": config.get("name", ""), "windows": [w.as_dict() for w in windows]}


def info(trace: Path) -> dict:
    counts = {name: 0 for name in OP_NAMES.values()}
    first = last = None
    markers = []
    for record in read_trace(trace):
        counts[OP_NAMES[record.op]] += 1
        first = record.time if first is None else first
        last = record.time
        if record.op == 3:
            markers.append({"time": record.time, "value": record.address, "tag": record.tag})
    return {"counts": counts, "first_time": first, "last_time": last, "markers": markers}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_info = sub.add_parser("info", help="summarize a trace")
    p_info.add_argument("--trace", type=Path, required=True)
    p_replay = sub.add_parser("replay", help="replay one configuration")
    p_replay.add_argument("--trace", type=Path, required=True)
    p_replay.add_argument("--config", type=Path, required=True)
    p_replay.add_argument("--output", type=Path, default=None)
    p_m9k = sub.add_parser("m9k", help="M9K estimate for one cache")
    p_m9k.add_argument("--size", type=int, required=True)
    p_m9k.add_argument("--ways", type=int, required=True)
    p_m9k.add_argument("--line", type=int, required=True)
    p_m9k.add_argument("--address-bits", type=int, default=26)
    p_m9k.add_argument("--read-only", action="store_true",
                       help="no dirty bit; tags packed beside the data")
    args = parser.parse_args(argv)
    try:
        if args.command == "info":
            result = info(args.trace)
        elif args.command == "replay":
            result = replay(args.trace, json.loads(args.config.read_text()))
        else:
            config = CacheConfig(args.size, args.ways, args.line)
            result = cache_m9k(config, args.address_bits, writable=not args.read_only,
                               packed_tags=args.read_only)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    text = json.dumps(result, indent=2)
    if getattr(args, "output", None):
        args.output.write_text(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
