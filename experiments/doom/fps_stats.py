import csv
import os
import statistics
import sys

if len(sys.argv) < 2:
    print(f"usage: {sys.argv[0]} <csv-file>")
    sys.exit(1)
path = sys.argv[1]
MAX_LINES = 20000
MAX_FPS = 1000

fps_values = []
with open(path, newline="") as f:
    # MangoHud logs have 2 metadata lines before the real header
    for lineno, line in enumerate(f, start=1):
        if lineno > MAX_LINES:
            break
        if lineno == 3:
            header = line.strip().split(",")
            fps_idx = header.index("fps")
        elif lineno > 3:
            row = line.strip().split(",")
            fps = float(row[fps_idx])
            if fps <= MAX_FPS:
                fps_values.append(fps)

fps_values.sort()
p99 = fps_values[int(len(fps_values) * 0.99) - 1]
p1 = fps_values[int(len(fps_values) * 0.01) - 1]
avg = statistics.mean(fps_values)

print(f"samples: {len(fps_values)}")
print(f"avg fps: {avg:.2f}")
print(f"p99 fps: {p99:.2f}")
print(f"p1 fps: {p1:.2f}")

scheduler = os.path.splitext(os.path.basename(path))[0]
with open("results.csv", "a", newline="") as f:
    writer = csv.writer(f, lineterminator="\n")
    writer.writerow([
        scheduler,
        f"{avg:.2f}",
        f"{fps_values[0]:.2f}",
        f"{fps_values[-1]:.2f}",
        f"{p99:.2f}",
        f"{p1:.2f}",
    ])
print(f"wrote {scheduler} results to results.csv")
