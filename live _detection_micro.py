import os
import threading
import time
import cv2
import numpy as np
import serial

# --- CONFIGURATION ---
# Fixed typo: changed ':' to '.' in IP, and used '/mjpegfeed' for lower latency
STREAM_URL = "http://10.235.41.177:4747/mjpegfeed"
COM_PORT = "COM3"
BAUD_RATE = 115200

MIN_PARTICLE_AREA = 15
MAX_PARTICLE_AREA = 5000

# Global storage for live sensor values from ESP32
esp32_data = {"turbidity": 0, "tds": 0}

# 1. Connect to ESP32 over Serial
try:
  esp32 = serial.Serial(COM_PORT, BAUD_RATE, timeout=0.1)
  time.sleep(2)  # Allow ESP32 reboot cycle to complete
  print(f"Connected to ESP32 on {COM_PORT}")
except Exception as e:
  print(
      f"⚠️ Warning: Could not open {COM_PORT}. Continuing video only. Error: {e}"
  )
  esp32 = None


def read_from_esp32_loop():
  """Background thread to continuously read sensor values without lagging video."""
  global esp32_data
  while esp32 and esp32.is_open:
    try:
      if esp32.in_waiting > 0:
        raw_line = esp32.readline().decode("utf-8", errors="ignore").strip()
        # Expecting format: DATA:<turbidity_percent>,<tds_ppm>
        if raw_line.startswith("DATA:"):
          parts = raw_line.replace("DATA:", "").split(",")
          if len(parts) == 2:
            esp32_data["turbidity"] = int(float(parts[0]))
            esp32_data["tds"] = int(float(parts[1]))
    except Exception:
      pass
    time.sleep(0.02)


# Start background listener thread
if esp32:
  listener_thread = threading.Thread(target=read_from_esp32_loop, daemon=True)
  listener_thread.start()


def send_to_esp32(message):
  """Sends command string to ESP32 over USB."""
  if esp32 and esp32.is_open:
    try:
      esp32.write((message + "\n").encode("utf-8"))
    except Exception as err:
      print("Serial write error:", err)


def detect_particles(img):
  """Detects microplastics, overlays boxes, and returns count."""
  annotated = img.copy()
  gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
  blurred = cv2.GaussianBlur(gray, (5, 5), 0)

  thresh = cv2.adaptiveThreshold(
      blurred,
      255,
      cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
      cv2.THRESH_BINARY_INV,
      15,
      3,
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
      count += 1
      x, y, w, h = cv2.boundingRect(cnt)
      cv2.rectangle(annotated, (x, y), (x + w, y + h), (0, 255, 0), 2)
      cv2.putText(
          annotated,
          f"{int(area)}px",
          (x, max(15, y - 5)),
          cv2.FONT_HERSHEY_SIMPLEX,
          0.4,
          (0, 255, 0),
          1,
      )

  return annotated, count


# 2. Connect to DroidCam
cap = cv2.VideoCapture(STREAM_URL)
if not cap.isOpened():
  print(f"Error: Unable to connect to DroidCam at {STREAM_URL}")
  exit()

print("Microplastic Detector Active. Press [ESC] to quit.")
last_serial_send = 0

while True:
  ret, frame = cap.read()
  if not ret or frame is None:
    print("Stream disconnected or frame dropped.")
    time.sleep(0.1)
    continue

  processed_frame, particle_count = detect_particles(frame)

  # 3. Send particle count to ESP32 once per second
  if time.time() - last_serial_send >= 1.0:
    send_to_esp32(f"PARTICLE_COUNT:{particle_count}")
    print(
        f"Sent: {particle_count} | Received Sensors -> Turbidity:"
        f" {esp32_data['turbidity']}% | TDS: {esp32_data['tds']} ppm"
    )
    last_serial_send = time.time()

  # 4. Overlay particle count AND live ESP32 sensor values on video
  cv2.putText(
      processed_frame,
      f"Particles: {particle_count}",
      (20, 35),
      cv2.FONT_HERSHEY_SIMPLEX,
      0.7,
      (0, 255, 255),
      2,
  )
  cv2.putText(
      processed_frame,
      f"Turbidity: {esp32_data['turbidity']}%",
      (20, 65),
      cv2.FONT_HERSHEY_SIMPLEX,
      0.6,
      (0, 255, 0),
      2,
  )
  cv2.putText(
      processed_frame,
      f"TDS: {esp32_data['tds']} ppm",
      (20, 95),
      cv2.FONT_HERSHEY_SIMPLEX,
      0.6,
      (0, 255, 0),
      2,
  )

  cv2.imshow("Microplastic Live Detection", processed_frame)

  if cv2.waitKey(1) & 0xFF == 27:  # ESC to exit
    break

cap.release()
cv2.destroyAllWindows()
if esp32 and esp32.is_open:
  esp32.close()