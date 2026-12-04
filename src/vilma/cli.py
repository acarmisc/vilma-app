from __future__ import annotations

import argparse
import sys

from vilma import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vilma", description="Vilma — meeting minutes from recordings"
    )
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("version", help="print version")

    serve = sub.add_parser("serve", help="start the server")
    serve.add_argument("--host", default=None, help="bind host (default: VILMA_HOST or 127.0.0.1)")
    serve.add_argument(
        "--port", type=int, default=None, help="bind port (default: VILMA_PORT or 8765)"
    )
    serve.add_argument("--data-dir", default=None, help="data directory (default: VILMA_DATA_DIR)")

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.cmd == "version":
        print(__version__)
        return

    if args.cmd == "serve":
        # M0 stub — real server lands in M1 (vilma.app)
        # Keep exit 0 so CI help check passes; print hint.
        host = args.host
        port = args.port
        # Attempt to import app if available (future-proof)
        try:
            from vilma.config import get_config

            cfg = get_config()
            host = host or cfg.host
            port = port or cfg.port
            if args.data_dir:
                import os

                os.environ["VILMA_DATA_DIR"] = args.data_dir
                get_config.cache_clear()
        except Exception:
            pass

        # Try real app
        try:
            import uvicorn

            from vilma.app import app  # type: ignore

            uvicorn.run(app, host=host or "127.0.0.1", port=port or 8765)
            return
        except ImportError:
            print(
                "vilma serve: not yet implemented (M1) — use VILMA_* env",
                file=sys.stderr,
            )
            print(f"would serve on {host or '127.0.0.1'}:{port or 8765}")
            return
        except Exception as exc:
            print(f"vilma serve failed: {exc}", file=sys.stderr)
            sys.exit(1)

    # no subcommand → show help (so `vilma --help` works)
    parser.print_help()


if __name__ == "__main__":
    main()
