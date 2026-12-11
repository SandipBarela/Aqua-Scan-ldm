import serial
import time

COM_PORT = "COM3"
BAUD_RATE = 115200
esp32 = None
try:
    esp32 = serial.Serial(COM_PORT, BAUD_RATE, timeout=1)
    time.sleep(2)
    print("Connected to ESP32 on", COM_PORT)
except Exception as e:
    print("Failed to connect to ESP32:", e)

def send_message(message):    
    if esp32 is None:
        print("ESP32 not connected")
        return
    try:
        msg = message + "\n"
        esp32.write(msg.encode())
        print("Message sent:", message)
    except Exception as e:
        print("Error sending message:", e)

def showMessage():
    print("Called Show Message")
    send_message("ambulance on way")
    time.sleep(5)
    send_message("")
    time.sleep(2)
    if esp32:
        esp32.close()
        print("Serial connection closed")
showMessage()
#import Ambulace_IOT
#Ambulance_IOT.showMessage()