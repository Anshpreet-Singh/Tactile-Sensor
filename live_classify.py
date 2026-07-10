import socket
import json
import threading
import queue
import sys
from collections import deque
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation
import matplotlib.gridspec as gridspec

# --- Configuration ---
UDP_PORT = 4210
NUM_SAMPLES = 1000
BASELINE_FILE = "baseline.json"
CALIBRATION_FILE = "calibration.json"

# --- Noise Filtering Parameters ---
WINDOW = 5            # Small window for raw pre-filtering
EMA_ALPHA = 0.25      # Lower = smoother/less noise, higher = faster response (range: 0.01 to 1.0)
NO_TOUCH_THRESHOLD = 1000
GLOW_SIGMA = 1.2      # Radius of the visual glow

# Physical dimensions (width x height) for aspect ratio
PHYSICAL_WIDTH = 28.0
PHYSICAL_HEIGHT = 16.0
HISTORY_LEN = 150

# --- Globals ---
data_queue = queue.Queue()
cells = {}
GRID_ROWS = 0
GRID_COLS = 0

def capture_baseline(sock):
    """Listens to the UDP stream and calculates the resting baseline."""
    print(f"Listening on UDP port {UDP_PORT}...")
    print("Make sure sensors/magnets are in the resting 'no touch' position.")
    input("Press Enter to start baseline capture...")

    readings = []
    while len(readings) < NUM_SAMPLES:
        data, addr = sock.recvfrom(1024)
        line = data.decode().strip()

        try:
            s1x, s1y, s1z, s2x, s2y, s2z = map(int, line.split(","))
        except ValueError:
            continue

        if -9999 in (s1x, s1y, s1z, s2x, s2y, s2z):
            continue  # Skip failed reads

        readings.append((s1x, s1y, s1z, s2x, s2y, s2z))
        if len(readings) % 200 == 0:
            print(f"  {len(readings)}/{NUM_SAMPLES} collected...")

    n = len(readings)
    avg = [sum(r[i] for r in readings) / n for i in range(6)]

    baseline = {
        "sensor1": {"x": avg[0], "y": avg[1], "z": avg[2]},
        "sensor2": {"x": avg[3], "y": avg[4], "z": avg[5]},
    }

    with open(BASELINE_FILE, "w") as f:
        json.dump(baseline, f, indent=2)

    print(f"\nBaseline saved to {BASELINE_FILE}:")
    print(json.dumps(baseline, indent=2))
    return baseline

def udp_listener(sock, b1, b2):
    """Background thread applying moving window pre-filter and EMA smoothing."""
    buf = deque(maxlen=WINDOW)
    filtered_delta = None

    while True:
        data, _ = sock.recvfrom(1024)
        try:
            vals = tuple(map(int, data.decode().strip().split(",")))
        except ValueError:
            continue

        if -9999 in vals:
            continue

        buf.append(vals)
        if len(buf) < WINDOW:
            continue

        # 1. Block Window Average
        avg = [sum(v[i] for v in buf) / len(buf) for i in range(6)]
        s1x, s1y, s1z, s2x, s2y, s2z = avg

        # 2. Compute Raw Delta
        raw_delta = np.array([s1x - b1["x"], s1y - b1["y"], s1z - b1["z"],
                              s2x - b2["x"], s2y - b2["y"], s2z - b2["z"]])

        # 3. Apply Exponential Moving Average (EMA) Filter
        if filtered_delta is None:
            filtered_delta = raw_delta
        else:
            filtered_delta = EMA_ALPHA * raw_delta + (1 - EMA_ALPHA) * filtered_delta

        data_queue.put(filtered_delta.copy())

def classify(delta):
    """Predicts a smooth continuous coordinate using Inverse Distance Weighting (IDW)."""
    mag = np.linalg.norm(delta)
    if mag < NO_TOUCH_THRESHOLD or not cells:
        return None, mag

    # Calculate Euclidean distances to all calibrated sensor vector signatures
    candidates = []
    for pos, vec in cells.items():
        dist = np.linalg.norm(delta - vec)
        candidates.append((dist, pos))

    # Sort candidates by proximity
    candidates.sort(key=lambda x: x[0])

    # Select top k neighbors for continuous coordinate interpolation
    k = min(3, len(candidates))
    top_k = candidates[:k]

    # If perfect match found, return instantly to prevent division by zero
    if top_k[0][0] < 1e-5:
        return (float(top_k[0][1][0]), float(top_k[0][1][1])), mag

    # Compute inverse distance weights
    weights = [1.0 / (c[0] + 1e-6) for c in top_k]
    total_weight = sum(weights)

    # Perform weighted average calculation for row and column coordinates
    avg_row = sum(top_k[i][1][0] * weights[i] for i in range(k)) / total_weight
    avg_col = sum(top_k[i][1][1] * weights[i] for i in range(k)) / total_weight

    return (avg_row, avg_col), mag

def render_glow(center, intensity):
    """Generates continuous coordinate hot-spot mapping distributions."""
    rr, cc = np.meshgrid(np.arange(GRID_ROWS), np.arange(GRID_COLS), indexing="ij")
    dist2 = (rr - center[0]) ** 2 + (cc - center[1]) ** 2
    return intensity * np.exp(-dist2 / (2 * GLOW_SIGMA ** 2))

def main():
    global cells, GRID_ROWS, GRID_COLS

    # Initialize Single Socket Connection
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("0.0.0.0", UDP_PORT))
    except OSError as e:
        print(f"Error binding to port {UDP_PORT}: {e}")
        sys.exit(1)

    # Phase 1: Capture Calibration Baseline
    print("\n--- PHASE 1: BASELINE CAPTURE ---")
    baseline = capture_baseline(sock)
    b1, b2 = baseline["sensor1"], baseline["sensor2"]

    # Phase 2: Live Processing Environment Check
    print("\n--- PHASE 2: LIVE CLASSIFICATION ---")
    try:
        with open(CALIBRATION_FILE) as f:
            calib = json.load(f)
        GRID_ROWS, GRID_COLS = calib["grid_rows"], calib["grid_cols"]
        cells = {tuple(map(int, k.split(","))): np.array(v) for k, v in calib["cells"].items()}
        print(f"Loaded {len(cells)} calibrated cells ({GRID_ROWS}x{GRID_COLS} grid)")
    except FileNotFoundError:
        print(f"\n[!] Error: {CALIBRATION_FILE} not found. Please run your calibration script first.")
        sock.close()
        sys.exit(1)

    # Initialize Listener Thread passing the actively bound socket instance
    t = threading.Thread(target=udp_listener, args=(sock, b1, b2), daemon=True)
    t.start()

    # Visual Output Configurations
    fig_w = 16
    fig_h = fig_w * (PHYSICAL_HEIGHT / PHYSICAL_WIDTH) * 0.6
    fig = plt.figure(figsize=(fig_w, fig_h))
    gs = gridspec.GridSpec(1, 2, width_ratios=[1, 1.3], figure=fig)

    ax_heatmap = fig.add_subplot(gs[0, 0])
    ax_line = fig.add_subplot(gs[0, 1])

    img = ax_heatmap.imshow(np.zeros((GRID_ROWS, GRID_COLS)), cmap="hot", vmin=0, vmax=1,
                             origin="upper", aspect="equal",
                             extent=[0, PHYSICAL_WIDTH, PHYSICAL_HEIGHT, 0])

    ax_heatmap.set_title("Tactile Skin — Live Touch Location")
    ax_heatmap.set_xlabel("Width (mm)")
    ax_heatmap.set_ylabel("Height (mm)")

    cell_w = PHYSICAL_WIDTH / GRID_COLS
    cell_h = PHYSICAL_HEIGHT / GRID_ROWS
    for c in range(GRID_COLS + 1):
        ax_heatmap.axvline(c * cell_w, color="cyan", linewidth=0.5, alpha=0.5)
    for r in range(GRID_ROWS + 1):
        ax_heatmap.axhline(r * cell_h, color="cyan", linewidth=0.5, alpha=0.5)

    fig.colorbar(img, ax=ax_heatmap, fraction=0.03, pad=0.04, label="Relative pressure")
    status_text = ax_heatmap.text(0.5, -0.12, "", transform=ax_heatmap.transAxes, ha="center", fontsize=12)

    history = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)
    line, = ax_line.plot(range(HISTORY_LEN), list(history), color="orange", linewidth=1.5)
    ax_line.axhline(NO_TOUCH_THRESHOLD, color="gray", linestyle="--", linewidth=1, label="No-touch threshold")

    ax_line.set_title("Pressure Magnitude Over Time")
    ax_line.set_xlabel(f"Last {HISTORY_LEN} frames (~{HISTORY_LEN * 0.1:.0f}s)")
    ax_line.set_ylabel("|delta| magnitude")
    ax_line.set_xlim(0, HISTORY_LEN - 1)
    ax_line.legend(loc="upper right", fontsize=8)

    def update(frame):
        latest = None
        while not data_queue.empty():
            latest = data_queue.get()

        if latest is not None:
            cell, mag = classify(latest)
            history.append(mag)
            line.set_ydata(list(history))
            ax_line.set_ylim(0, max(max(history), NO_TOUCH_THRESHOLD * 1.2))

            if cell is not None:
                intensity = min(mag / (NO_TOUCH_THRESHOLD * 5), 1.0)
                grid = render_glow(cell, intensity)
                # Display high-precision floating coordinates
                status_text.set_text(f"Touch at row={cell[0]:.2f}, col={cell[1]:.2f}  |mag|={mag:.0f}")
            else:
                grid = np.zeros((GRID_ROWS, GRID_COLS))
                status_text.set_text(f"No touch  |mag|={mag:.0f}")

            img.set_data(grid)

        return img, status_text, line

    ani = animation.FuncAnimation(fig, update, interval=100, blit=False, cache_frame_data=False)
    plt.tight_layout()
    plt.show()

if __name__ == "__main__":
    main()