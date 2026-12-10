"""Start the local operator desk and open it once application startup finishes."""

import argparse
import errno
import os
import socket
import threading
import time
import webbrowser
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import urlencode

import uvicorn

from .benchmark import CASES, trial_environment
from .data import Dataset
from .providers import Providers
from .web import ROOT


def loopback_listener():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", 8000))
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
            listener.bind(("127.0.0.1", 0))
    except BaseException:
        listener.close()
        raise
    return listener


def open_after_startup(server, url):
    deadline = time.monotonic() + 20
    while not server.started and not server.should_exit and time.monotonic() < deadline:
        time.sleep(0.1)
    if server.started and not server.should_exit:
        webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser(description="Open the local Marico Call Desk")
    parser.add_argument("--check", action="store_true", help="Check the workbook and credential configuration")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--trial", choices=CASES, help="Open an isolated microphone trial in the browser")
    selection.add_argument("--retailer", help="Open the call desk with this retailer selected")
    parser.add_argument("--fresh", action="store_true", help="Use a separate rehearsal database with fresh stock")
    args = parser.parse_args()
    try:
        workbook = Path(os.getenv("MARICO_WORKBOOK", ROOT / "Marico_Synthetic_Data.xlsx"))
        dataset = Dataset(workbook)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not load the Marico workbook: {error}\n")
    if args.retailer and args.retailer not in dataset.retailers:
        parser.error("Unknown retailer ID.")

    voice_ready = Providers().voice_ready
    print(f"Loaded {len(dataset.retailers)} retailers. Voice credentials {'configured' if voice_ready else 'missing'}.", flush=True)
    if args.trial and not voice_ready:
        parser.exit(1, "The microphone trial requires the configured speech and conversation credentials.\n")
    if args.trial:
        print(f"{args.trial}  {CASES[args.trial].task}", flush=True)
    if args.check:
        return

    try:
        listener = loopback_listener()
    except OSError as error:
        parser.exit(1, f"Could not open the local server: {error.strerror}.\n")
    with listener:
        params = {"mode": "voice"} if voice_ready else {}
        if args.trial:
            params = trial_environment(args.trial)
        else:
            if args.fresh:
                os.environ["MARICO_DB"] = str(Path(mkdtemp(prefix=f"marico-{args.retailer or 'run'}-")) / "call.sqlite3")
            if args.retailer:
                params["retailer"] = args.retailer
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            "marico.web:app", host="127.0.0.1", port=port, access_log=False,
        ))
        url = f"http://127.0.0.1:{port}/" + (f"?{urlencode(params)}" if params else "")
        print(f"Marico Call Desk will open at {url}. Leave this window open while using it.", flush=True)
        threading.Thread(target=open_after_startup, args=(server, url), daemon=True).start()
        server.run(sockets=[listener])
        if not server.started:
            parser.exit(1, "The call desk did not finish starting. See the startup message above.\n")


if __name__ == "__main__":
    main()
