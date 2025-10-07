import argparse
import asyncio
import logging

from src.listener import run_listener


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Continuous KOL tweet listener")
    parser.add_argument(
        "--interval",
        type=int,
        default=3600,
        help="Polling interval in seconds between timeline refreshes (default: 3600).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        asyncio.run(run_listener(interval_seconds=args.interval))
    except KeyboardInterrupt:
        logging.info("Listener stopped by user")


if __name__ == "__main__":
    main()
