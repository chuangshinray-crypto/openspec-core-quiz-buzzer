import argparse
from getpass import getpass
import logging

from .app import create_app


def main():
    parser = argparse.ArgumentParser(description="啟動本機課堂搶答系統")
    parser.add_argument("--mode", choices=("demo", "google"), default="demo", help="離線合成或 Google Sheets")
    parser.add_argument("--port", type=int, default=8000, help="本機連接埠")
    args = parser.parse_args()

    code = None
    if args.mode == "demo":
        code = getpass("請設定本次老師通行碼（至少 8 字元）：")
        if len(code) < 8:
            parser.error("老師通行碼需至少 8 字元。")

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app = create_app(code, mode=args.mode)
    print(f"請開啟 http://127.0.0.1:{args.port}/teacher/")
    app.run(host="127.0.0.1", port=args.port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
