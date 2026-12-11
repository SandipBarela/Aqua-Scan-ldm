import threading
import time
import serial

# Match your actual ESP32 port (COM3 or COM5)
COM_PORT = "COM3"
BAUD_RATE = 115200

try:
  esp32 = serial.Serial(COM_PORT, BAUD_RATE, timeout=0.1)
  time.sleep(2)  # Wait for ESP32 reset
  print(f"Connected to ESP32 on {COM_PORT}")
except Exception as e:
  print(f"Failed to connect to ESP32 on {COM_PORT}: {e}")
  exit()


def listen_to_esp32():
  """Background thread that continuously reads and prints incoming telemetry."""
  while esp32 and esp32.is_open:
    try:
      if esp32.in_waiting > 0:
        line = esp32.readline().decode("utf-8", errors="ignore").strip()
        if line.startswith("DATA:"):
          # Format from ESP32: DATA:<turbidity_percent>,<tds_ppm>
          values = line.replace("DATA:", "").split(",")
          if len(values) == 2:
            print(
                f"\n[LIVE SENSORS] Turbidity: {values[0]}% | TDS: {values[1]}"
                " ppm"
            )
            print("Choice (1-6): ", end="", flush=True)
        elif line:
          print(f"\n[ESP32]: {line}")
          print("Choice (1-6): ", end="", flush=True)
    except Exception:
      break
    time.sleep(0.05)


# Start background listener thread
listener_thread = threading.Thread(target=listen_to_esp32, daemon=True)
listener_thread.start()


def send_message(message):
  """Encodes and sends a string message terminated by a newline to the ESP32."""
  try:
    msg = (message + "\n").encode("utf-8")
    esp32.write(msg)
    print(f"-> Message sent: {message}")
  except Exception as e:
    print(f"Error sending message: {e}")


def main():
  while True:
    print("\n--- Microplastic Monitoring Menu ---")
    print("1. Alert: High Microplastic Concentration")
    print("2. Status: Sample Normal / Low Contamination")
    print("3. Trigger Filter / Purifier Actuator")
    print("4. Send Particle Count Data")
    print("5. Send Custom Command")
    print("6. Exit")

    choice = input("Enter choice (1-6): ").strip()

    if choice == "1":
      send_message("ALERT_HIGH_MICROPLASTICS")

    elif choice == "2":
      send_message("STATUS_CLEAN")

    elif choice == "3":
      send_message("ACTUATE_FILTER_ON")

    elif choice == "4":
      count = input("Enter detected particle count: ").strip()
      if count.isdigit():
        send_message(f"PARTICLE_COUNT:{count}")
      else:
        print("Invalid count. Please enter an integer.")

    elif choice == "5":
      custom_message = input("Enter custom command: ").strip()
      send_message(custom_message)

    elif choice == "6":
      print("Closing serial connection and exiting...")
      esp32.close()
      break

    else:
      print("Invalid choice, please select 1 to 6.")


if __name__ == "__main__":
  main()