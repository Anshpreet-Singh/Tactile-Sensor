import socket
import json
import os
import sys
import time

UDP_PORT = 4210
BASELINE_FILE = "baseline.json"
CALIBRATION_FILE = "calibration.json"

GRID_ROWS = 3
GRID_COLS = 3

PRESSES_PER_CELL = 3
PRESS_DURATION = 5.0        # seconds per press
MAX_READINGS_PER_PRESS = 200

with open(BASELINE_FILE) as f:
    baseline = json.load(f)
b1, b2 = baseline["sensor1"], baseline["sensor2"]

if os.path.exists(CALIBRATION_FILE):
    with open(CALIBRATION_FILE) as f:
        calibration = json.load(f)
else:
    calibration = {"grid_rows": GRID_ROWS, "grid_cols": GRID_COLS, "cells": {}}

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", UDP_PORT))
sock.settimeout(0.5)
print(f"Listening on UDP port {UDP_PORT}...")

def collect_for_duration(duration, max_readings):
    readings = []
    start = time.time()
    while time.time() - start < duration and len(readings) < max_readings:
        try:
            data, _ = sock.recvfrom(1024)
        except socket.timeout:
            continue
        try:
            vals = tuple(map(int, data.decode().strip().split(",")))
        except ValueError:
            continue
        if -9999 in vals:
            continue
        readings.append(vals)
    return readings

def average_vector(readings):
    n = len(readings)
    avg = [sum(r[i] for r in readings) / n for i in range(6)]
    s1x, s1y, s1z, s2x, s2y, s2z = avg
    return [s1x - b1["x"], s1y - b1["y"], s1z - b1["z"],
            s2x - b2["x"], s2y - b2["y"], s2z - b2["z"]]

total = GRID_ROWS * GRID_COLS
print(f"Calibrating a {GRID_ROWS}x{GRID_COLS} grid ({total} cells).")
print(f"For each cell you will press {PRESSES_PER_CELL} times, {PRESS_DURATION:.0f}s each.")
print("Type 's' + Enter to skip a cell, 'q' + Enter to quit and save progress.\n")

for r in range(GRID_ROWS):
    for c in range(GRID_COLS):
        key = f"{r},{c}"
        if key in calibration["cells"]:
            continue

        cmd = input(f"Cell (row={r}, col={c}) [{len(calibration['cells'])}/{total} done] "
                    f"— Enter to start {PRESSES_PER_CELL} presses, s=skip, q=quit: ")
        if cmd.strip().lower() == "q":
            with open(CALIBRATION_FILE, "w") as f:
                json.dump(calibration, f, indent=2)
            print(f"Saved progress: {len(calibration['cells'])}/{total} cells -> {CALIBRATION_FILE}")
            sock.close()
            sys.exit()
        if cmd.strip().lower() == "s":
            continue

        all_readings = []
        for p in range(1, PRESSES_PER_CELL + 1):
            input(f"  Press {p}/{PRESSES_PER_CELL}: hold cell ({r},{c}) now, then hit Enter to start 5s capture...")
            print(f"    Recording... hold steady for {PRESS_DURATION:.0f}s")
            readings = collect_for_duration(PRESS_DURATION, MAX_READINGS_PER_PRESS)
            print(f"    -> got {len(readings)} readings, you can release now")
            all_readings.extend(readings)

        if len(all_readings) == 0:
            print("  No valid readings captured, cell NOT saved. Try again.")
            continue

        vector = average_vector(all_readings)
        calibration["cells"][key] = vector
        print(f"  -> recorded from {len(all_readings)} total readings: {[round(v, 1) for v in vector]}\n")

        with open(CALIBRATION_FILE, "w") as f:
            json.dump(calibration, f, indent=2)

print(f"\nCalibration complete: {len(calibration['cells'])}/{total} cells saved to {CALIBRATION_FILE}")
sock.close()
