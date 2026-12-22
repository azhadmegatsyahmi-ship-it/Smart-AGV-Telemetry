"""
Smart AGV: start every Python part with one command
Group A MB, FSB32104 IoT and Data Analytics

Starts these three together and stops them together:
  fleet_sim.py         AGV-02 to AGV-11
  dispatcher.py        position and task of all 11 AGVs
  station_monitor.py   the window, already connected to the Arduino and the PLC
                       (so bridge.py and plc_bridge.py are not needed)

Proteus and CX-Simulator are separate programs. Start those two yourself.

Keep this file in the same folder as the other scripts.
Install:  python -m pip install -r requirements.txt
Run:      python run_all.py
Without Proteus and CX-Simulator (stand-ins):  python run_all.py --fake
To stop:  close the window, or press Ctrl+C in the Command Prompt
"""
import argparse
import importlib.util
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
FILES = ("bridge.py", "fleet_sim.py", "dispatcher.py", "station_monitor.py",
         "plc_station/plc_ui.py", "plc_station/plc_bridge.py")
PACKAGES = {"PyQt6": "PyQt6", "serial": "pyserial", "paho": "paho-mqtt"}  # import name: pip name
STOP_S = 6              # how long the programs get to stop by themselves


def check_setup():
    """Stop with a clear message if a file or a Python package is missing."""
    missing = [name for name in FILES if not (FOLDER / name).is_file()]
    if missing:
        sys.exit(f"Missing next to run_all.py: {', '.join(missing)}\n"
                 "Unzip the whole folder and keep its layout.")
    missing = [pip for name, pip in PACKAGES.items() if importlib.util.find_spec(name) is None]
    if missing:
        sys.exit(f"Missing Python packages. Run this once, then try again:\n"
                 f"  python -m pip install {' '.join(missing)}")


def check_broker(broker, port):
    try:
        socket.create_connection((broker, port), timeout=10).close()
    except OSError as error:
        sys.exit(f"Cannot reach the MQTT broker {broker}:{port} ({error})\n"
                 "Check that both laptops are on the same Wi-Fi and Mosquitto is running.\n"
                 "If the broker IP changed, run run_all.bat --broker NEW_IP")


def print_reminder(args):
    if args.fake:
        print("Using stand-ins, so Proteus and CX-Simulator are not needed.")
    else:
        print("Python cannot start these for you:\n"
              "  1. Virtual COM cables: COM1-COM2 and COM5-COM7 exist (com0com or VSPE)\n"
              "  2. Proteus: open the project and press Play\n"
              "  3. CX-Simulator: start it from the Windows Start menu, then transfer the\n"
              "     program with CX-Programmer and choose Monitor mode")
        if args.no_connect:
            print("Then press Connect in both panels of the window.")
        else:
            print(f"The window connects to {args.arduino_port} (Arduino) and {args.plc_port} (PLC) "
                  "by itself.\nIf a panel shows a problem, fix it and press Connect in that panel.")
    print("To stop everything: close the window, or press Ctrl+C here.\n", flush=True)


class Program:
    """One script, running in the background."""

    def __init__(self, name, arguments, verbose):
        self.name, self.verbose = name, verbose
        self.reported = False
        self.last_lines = deque(maxlen=15)      # shown if the program stops by itself
        self.process = subprocess.Popen(
            [sys.executable, str(FOLDER / name), *arguments], cwd=FOLDER,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace",
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"})
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        for line in self.process.stdout:
            self.last_lines.append(line)
            if self.verbose:
                print(f"[{self.name}] {line}", end="", flush=True)

    def report_if_stopped(self):
        if self.process.poll() is None or self.reported:
            return
        self.reported = True
        self.reader.join(1)
        print(f"\n{self.name} stopped by itself. The rest keeps running. Its last lines were:")
        print("".join(f"  {line}" for line in self.last_lines), flush=True)


def stop(processes, wait_s):
    """Wait for the programs to stop, then end the ones that are still running."""
    deadline = time.monotonic() + wait_s
    for process in processes:
        try:
            process.wait(max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(3)
            except subprocess.TimeoutExpired:
                process.kill()


def run_window(args):
    """The monitor window, with the ports filled in and Connect already pressed."""
    import station_monitor as monitor
    app = monitor.QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(monitor.STYLE)
    window = monitor.Window(args.broker, args.broker_port)
    for panel, port in ((window.arduino_panel, args.arduino_port),
                        (window.plc_panel, args.plc_port)):
        panel.port.setText(port)
        panel.fake.setChecked(args.fake)
    if not args.no_connect:
        window.toggle_arduino()
        window.toggle_plc()
    signal.signal(signal.SIGINT, lambda *_: window.close())
    window.show()
    return app.exec()


def main():
    ap = argparse.ArgumentParser(description="Starts the fleet, the dispatcher and the monitor.")
    ap.add_argument("--fake", action="store_true",
                    help="stand-ins instead of Proteus and CX-Simulator")
    ap.add_argument("--bays", action="store_true",
                    help="also simulate bays 02 to 11 (AGV-02 to AGV-11 then wait for dock requests)")
    ap.add_argument("--arduino-port", default="COM2", help="Python end of the Arduino cable")
    ap.add_argument("--plc-port", default="COM7", help="Python end of the PLC cable")
    ap.add_argument("--no-connect", action="store_true",
                    help="open the window without connecting to the Arduino and the PLC")
    ap.add_argument("--broker", default="192.168.0.100")
    ap.add_argument("--broker-port", type=int, default=1883)
    ap.add_argument("--verbose", action="store_true",
                    help="show every message of the fleet and the dispatcher here")
    ap.add_argument("--window", action="store_true", help=argparse.SUPPRESS)  # used by itself
    args = ap.parse_args()

    if args.window:
        sys.exit(run_window(args))

    check_setup()
    check_broker(args.broker, args.broker_port)
    print_reminder(args)

    broker = ["--broker", args.broker, "--broker-port", str(args.broker_port)]
    programs, window, wait_s = [], None, 0
    try:
        programs.append(Program("fleet_sim.py", broker + ["--bays"] * args.bays, args.verbose))
        programs.append(Program("dispatcher.py", broker, args.verbose))
        window = subprocess.Popen([sys.executable, __file__, *sys.argv[1:], "--window"])
        while window.poll() is None:
            for program in programs:
                program.report_if_stopped()
            time.sleep(0.5)
        if window.returncode:
            print(f"The window stopped with an error (code {window.returncode}).")
    except KeyboardInterrupt:
        wait_s = STOP_S         # Ctrl+C reaches all the programs, so they stop by themselves
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        print("\nStopping...", flush=True)
        stop([p.process for p in programs] + ([window] if window else []), wait_s)
        print("Everything has stopped.")


if __name__ == "__main__":
    main()
