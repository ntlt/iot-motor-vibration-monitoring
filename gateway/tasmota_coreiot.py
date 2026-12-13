import getpass
import json
import os
import time
import paho.mqtt.client as mqtt
import serial

PORT = 'COM6'
KEYS = ('Temperature', 'AccelXAxis', 'AccelYAxis', 'AccelZAxis', 'GyroXAxis', 'GyroYAxis', 'GyroZAxis')

def main():
    username = os.environ.get('COREIOT_USERNAME') or input('CoreIOT MQTT username: ').strip()
    password = os.environ.get('COREIOT_PASSWORD') or getpass.getpass('CoreIOT MQTT password (hidden): ')
    client_id = os.environ.get('COREIOT_CLIENT_ID') or ''
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    client.username_pw_set(username, password)
    def on_connect(client, userdata, flags, reason_code, properties):
        print('CoreIOT MQTT:', 'connected' if not reason_code.is_failure else 'connection refused: ' + str(reason_code), flush=True)
    client.on_connect = on_connect
    client.connect('app.coreiot.io', 1883, keepalive=60)
    client.loop_start()
    print('Opening', PORT, '- keep ESP32 connected. Ctrl+C to stop.', flush=True)
    try:
        with serial.Serial(PORT, 115200, timeout=1) as device:
            time.sleep(5)
            while True:
                device.reset_input_buffer()
                device.write(b'Status 8\n')
                deadline = time.monotonic() + 5
                measurement = None
                while time.monotonic() < deadline:
                    line = device.readline().decode('utf-8', errors='replace')
                    marker = line.find('{"StatusSNS"')
                    if marker >= 0:
                        try:
                            measurement = json.loads(line[marker:])['StatusSNS'].get('MPU6050')
                        except (ValueError, KeyError, TypeError):
                            continue
                        break
                if measurement and all(key in measurement for key in KEYS):
                    payload = {key: measurement[key] for key in KEYS}
                    if client.is_connected():
                        result = client.publish('v1/devices/me/telemetry', json.dumps(payload), qos=1)
                        result.wait_for_publish(timeout=5)
                        print(time.strftime('%H:%M:%S'), 'sent' if result.is_published() else 'not acknowledged', json.dumps(payload), flush=True)
                    else:
                        print('CoreIOT MQTT is disconnected; retrying.', flush=True)
                else:
                    print('No complete MPU6050 response; check cable and sensor.', flush=True)
                time.sleep(5)
    finally:
        client.disconnect()
        client.loop_stop()

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nStopped.')
    except serial.SerialException:
        print('Cannot open COM6. Close Serial Monitor and check the USB cable.')
    except OSError:
        print('Network error connecting to CoreIOT; check network access.')
