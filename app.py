import threading
import time
import urllib.request
import cv2
from flask import Flask, Response, render_template
from flask_socketio import SocketIO
import numpy as np
import serial

# Looks for ui_for.html in the exact same folder as app.py
app = Flask(__name__, template_folder=".")
socketio = SocketIO(app, cors_allowed_origins="*")

# --- CONFIGURATION ---
STREAM_URL = "http://10.235.41.177:4747/mjpegfeed"
COM_PORT = "COM3"
BAUD_RATE = 115200

# Set to True once you have trained your LabelImg dataset into best.pt
USE_YOLO = False
YOLO_MODEL_PATH = "runs/detect/train/weights/best.pt"

# Strict microplastic size limits (rejects fingers, shadows, & container rims)
MIN_PARTICLE_AREA = 12
MAX_PARTICLE_AREA = 600

yolo_model = None
if USE_YOLO:
  from ultralytics import YOLO

  yolo_model = YOLO(YOLO_MODEL_PATH)

esp32_data = {"turbidity": 0, "tds": 0}
latest_frame = None
frame_lock = threading.Lock()

# 1. Connect to ESP32 over Serial
try:
  esp32 = serial.Serial(COM_PORT, BAUD_RATE, timeout=0.1)
  time.sleep(2)
  print(f"Connected to ESP32 on {COM_PORT}")
except Exception as e:
  print(
      f"⚠️ Warning: Could not open {COM_PORT}. Continuing video only. Error: {e}"
  )
  esp32 = None


def read_from_esp32_loop():
  """Continuously reads sensor values from ESP32 without lagging video."""
  global esp32_data
  while esp32 and esp32.is_open:
    try:
      if esp32.in_waiting > 0:
        raw_line = esp32.readline().decode("utf-8", errors="ignore").strip()
        if raw_line.startswith("DATA:"):
          parts = raw_line.replace("DATA:", "").split(",")
          if len(parts) == 2:
            esp32_data["turbidity"] = int(float(parts[0]))
            esp32_data["tds"] = int(float(parts[1]))
    except Exception:
      pass
    time.sleep(0.02)


if esp32:
  threading.Thread(target=read_from_esp32_loop, daemon=True).start()


def send_to_esp32(message):
  """Sends particle count command string to ESP32 over USB."""
  if esp32 and esp32.is_open:
    try:
      esp32.write((message + "\n").encode("utf-8"))
    except Exception as err:
      print("Serial write error:", err)


def detect_particles(img):
  """Scans ONLY inside the central cyan water-sample box to eliminate background noise."""
  annotated = img.copy()
  h, w, _ = img.shape

  # Define central 50% Region of Interest (ignores hands, shirt, and outer edges)
  x1, y1 = int(w * 0.25), int(h * 0.25)
  x2, y2 = int(w * 0.75), int(h * 0.75)
  cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 229, 255), 2)
  cv2.putText(
      annotated,
      "SAMPLE SCAN ZONE",
      (x1, max(20, y1 - 8)),
      cv2.FONT_HERSHEY_SIMPLEX,
      0.5,
      (0, 229, 255),
      1,
  )

  roi = img[y1:y2, x1:x2]

  # Option A: Use trained LabelImg YOLOv8 model if USE_YOLO = True
  if USE_YOLO and yolo_model is not None:
    results = yolo_model(roi, conf=0.55, verbose=False)[0]
    annotated[y1:y2, x1:x2] = results.plot()
    return annotated, len(results.boxes)

  # Option B: Strict OpenCV microplastic filter inside the center scan zone
  gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
  blurred = cv2.GaussianBlur(gray, (7, 7), 0)

  thresh = cv2.adaptiveThreshold(
      blurred,
      255,
      cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
      cv2.THRESH_BINARY_INV,
      21,
      12,
  )
  kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
  clean_thresh = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, kernel)

  contours, _ = cv2.findContours(
      clean_thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
  )
  count = 0

  for cnt in contours:
    area = cv2.contourArea(cnt)
    if MIN_PARTICLE_AREA <= area <= MAX_PARTICLE_AREA:
      x, y, bw, bh = cv2.boundingRect(cnt)
      aspect_ratio = float(bw) / max(1, bh)
      # Reject long straight container/rim lines
      if 0.2 <= aspect_ratio <= 5.0:
        count += 1
        cv2.rectangle(
            annotated,
            (x1 + x, y1 + y),
            (x1 + x + bw, y1 + y + bh),
            (0, 255, 0),
            2,
        )
        cv2.putText(
            annotated,
            f"{int(area)}px",
            (x1 + x, max(y1 + 12, y1 + y - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.35,
            (0, 255, 0),
            1,
        )

  return annotated, count


def calculate_dashboard_metrics(count, turbidity, tds):
  """Computes estimated mass, WQI, risk level, and WHO compliance status."""
  mass_ug_l = round(count * 0.45, 1)
  wqi = max(0, min(100, int(100 - (count * 1.5) - (turbidity * 0.4))))

  if count <= 5 and turbidity <= 15:
    risk = "SAFE"
    who = "COMPLIANT"
  elif count <= 20 and turbidity <= 40:
    risk = "MODERATE"
    who = "ADVISORY"
  else:
    risk = "CRITICAL"
    who = "NON-COMPLIANT"

  return mass_ug_l, wqi, risk, who


def camera_processing_loop():
  """Reads DroidCam MJPEG bytes directly via urllib and pushes frames + stats to the UI."""
  global latest_frame
  last_update = 0

  while True:
    try:
      stream = urllib.request.urlopen(STREAM_URL, timeout=5)
      byte_buffer = b""
      while True:
        byte_buffer += stream.read(4096)
        start_idx = byte_buffer.find(b"\xff\xd8")  # JPEG start marker
        end_idx = byte_buffer.find(b"\xff\xd9")  # JPEG end marker

        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
          jpg_bytes = byte_buffer[start_idx : end_idx + 2]
          byte_buffer = byte_buffer[end_idx + 2 :]

          img_array = np.frombuffer(jpg_bytes, dtype=np.uint8)
          frame = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
          if frame is None:
            continue

          processed_frame, particle_count = detect_particles(frame)

          ret_enc, buffer = cv2.imencode(".jpg", processed_frame)
          if ret_enc:
            with frame_lock:
              latest_frame = buffer.tobytes()

          if time.time() - last_update >= 0.5:
            send_to_esp32(f"PARTICLE_COUNT:{particle_count}")
            mass_ug_l, wqi_score, risk_level, who_status = (
                calculate_dashboard_metrics(
                    particle_count, esp32_data["turbidity"], esp32_data["tds"]
                )
            )
            socketio.emit(
                "stats_update",
                {
                    "count": particle_count,
                    "turbidity": esp32_data["turbidity"],
                    "tds": esp32_data["tds"],
                    "mass_ug_l": mass_ug_l,
                    "wqi_score": wqi_score,
                    "risk_level": risk_level,
                    "who_status": who_status,
                },
            )
            last_update = time.time()
    except Exception as err:
      print(f"Stream error ({err}), retrying in 2s...")
      time.sleep(2)


def generate_mjpeg():
  """Streams processed JPEG frames to the browser /video_feed route."""
  while True:
    with frame_lock:
      frame_bytes = latest_frame
    if frame_bytes:
      yield (
          b"--frame\r\n"
          b"Content-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n"
      )
    time.sleep(0.03)


@app.route("/")
def index():
  return render_template("ui_for.html")


@app.route("/video_feed")
def video_feed():
  return Response(
      generate_mjpeg(), mimetype="multipart/x-mixed-replace; boundary=frame"
  )


if __name__ == "__main__":
  threading.Thread(target=camera_processing_loop, daemon=True).start()
  print("Dashboard live at: http://127.0.0.1:5000")
  socketio.run(app, host="0.0.0.0", port=5000, debug=False)