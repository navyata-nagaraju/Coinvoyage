"""Command line entry point.

  python -m coinvoyage serve          start the web app on http://localhost:5000
  python -m coinvoyage demo           fill a separate demo database with example data
  python -m coinvoyage summary        print this week's summary as JSON (used by n8n)
"""
import argparse
import json
import os

from dotenv import load_dotenv


def main():
    load_dotenv()
    p = argparse.ArgumentParser(prog="coinvoyage")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=int(os.getenv("PORT", 5000)))
    s.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    s.add_argument("--db", default=None)
    d = sub.add_parser("demo")
    d.add_argument("--db", default="demo.db")
    sub.add_parser("summary").add_argument("--db", default=None)
    args = p.parse_args()

    if args.cmd == "serve":
        from .server import create_app
        create_app(args.db).run(host=args.host, port=args.port, debug=False)
    elif args.cmd == "demo":
        from .demo import load_demo
        from .ledger import Ledger
        from .store import Store
        if os.path.exists(args.db):
            os.remove(args.db)
        load_demo(Ledger(Store(args.db)))
        print(f"Demo data written to {args.db}. Run: python -m coinvoyage serve --db {args.db}")
    elif args.cmd == "summary":
        from .ledger import Ledger
        from .store import Store
        print(json.dumps(Ledger(Store(args.db or os.getenv("COINVOYAGE_DB", "coinvoyage.db"))).weekly_summary(), indent=2))


if __name__ == "__main__":
    main()
