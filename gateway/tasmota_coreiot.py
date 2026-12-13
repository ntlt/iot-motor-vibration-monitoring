import getpass
import csv
from datetime import datetime
from pathlib import Path
import json
import os
import threading
import sys
import local_dashboard
import detector
import time
import paho.mqtt.client as mqtt
import serial

SENSOR_PORT = 'COM6'
MOTOR_PORT = 'COM5'
KEYS = ('Temperature', 'AccelXAxis', 'AccelYAxis', 'AccelZAxis', 'GyroXAxis', 'GyroYAxis', 'GyroZAxis')
lock = threading.Lock()
motor = None
motor_state = False
ai_ready_at = 0.0
latest_sensor = None
latest_sensor_time = 0.0
latest_detection = None
mqtt_client = None
event_path = Path(__file__).resolve().parent / 'events.csv'
last_event_state = None

def record_detection(result, sensor):
    global last_event_state
    state = bool(result['anomaly'])
    if state == last_event_state:
        return
    last_event_state = state
    try:
        with event_path.open('a', encoding='utf-8', newline='') as f:
            writer = csv.writer(f)
            if f.tell() == 0:
                writer.writerow(['time', 'state', 'score', 'temperature'])
            writer.writerow([datetime.now().astimezone().isoformat(timespec='seconds'), 'abnormal' if state else 'normal', result.get('anomalyScore', ''), sensor.get('Temperature', '')])
    except OSError as exc:
        last_event_state = None
        print('Cannot save AI event:', exc, flush=True)

def recent_events():
    try:
        with event_path.open(encoding='utf-8', newline='') as f:
            from collections import deque
            return list(reversed(deque(csv.DictReader(f), maxlen=30)))
    except (OSError, csv.Error):
        return []

def set_motor(state):
    global motor_state, latest_detection, ai_ready_at
    with lock:
        if motor is None or not motor.is_open:
            raise RuntimeError('YoloUNO serial unavailable')
        motor.reset_input_buffer()
        motor.write(b'1' if state else b'0')
        motor.flush()
        expected = b'Motor run' if state else b'Motor stopped'
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if motor.readline().strip() == expected:
                break
        else:
            if state:
                motor.write(b'0')
                motor.flush()
            raise RuntimeError('YoloUNO did not acknowledge the command')
        if state != motor_state:
            motor_state = state
            ai_ready_at = time.monotonic() + 5 if state else 0.0
            latest_detection = None
            detector.reset()
    return state

def sync_motor_feedback():
    global motor_state, latest_detection, ai_ready_at
    with lock:
        if motor is None or not motor.is_open:
            return
        while motor.in_waiting:
            line = motor.readline().decode('utf-8', errors='replace').strip()
            if line.startswith('WEB '):
                print('YoloUNO', line, flush=True)
            elif line in ('Motor run', 'Motor stopped'):
                state = line == 'Motor run'
                if state != motor_state:
                    motor_state = state
                    ai_ready_at = time.monotonic() + 5 if state else 0.0
                    latest_detection = None
                    detector.reset()
                    if mqtt_client and mqtt_client.is_connected():
                        mqtt_client.publish('v1/devices/me/telemetry', json.dumps({'motorState': state, 'aiActive': False}), qos=1)
                    print('YoloUNO web command:', 'run' if state else 'stop', flush=True)

def local_status():
    return {'motorAvailable': motor is not None and motor.is_open, 'motorState': motor_state,
            'sensor': latest_sensor, 'sensorFresh': time.monotonic() - latest_sensor_time < 30, 'detection': latest_detection}

def local_motor_command(state):
    set_motor(state)
    if mqtt_client and mqtt_client.is_connected():
        mqtt_client.publish('v1/devices/me/telemetry', json.dumps({'motorState': state, 'aiActive': False}), qos=1)
    print('Local motor command:', 'run' if state else 'stop', flush=True)

def main():
    global motor, latest_sensor, latest_sensor_time, latest_detection, mqtt_client
    username = os.environ.get('COREIOT_USERNAME') or input('CoreIOT MQTT username: ').strip()
    password = os.environ.get('COREIOT_PASSWORD') or getpass.getpass('CoreIOT MQTT password (hidden): ')
    client_id = os.environ.get('COREIOT_CLIENT_ID') or ''
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    client.username_pw_set(username, password)
    mqtt_client = client
    def on_connect(c, userdata, flags, reason_code, properties):
        print('CoreIOT MQTT:', 'connected' if not reason_code.is_failure else 'connection refused: ' + str(reason_code), flush=True)
        if not reason_code.is_failure:
            c.subscribe('v1/devices/me/rpc/request/+', qos=1)
            c.publish('v1/devices/me/telemetry', json.dumps({'motorState': False}), qos=1)
    def on_disconnect(c, userdata, flags, reason_code, properties):
        try:
            set_motor(False)
            print('MQTT disconnected: motor stop command sent.', flush=True)
        except (RuntimeError, serial.SerialException):
            print('MQTT disconnected; could not send motor stop.', flush=True)
    def on_message(c, userdata, message):
        try:
            request = json.loads(message.payload.decode('utf-8'))
            method = request.get('method')
            params = request.get('params')
            if method in ('setMotor', 'setValue'):
                if not isinstance(params, bool):
                    raise ValueError('Expected boolean parameter')
                state = set_motor(params)
                c.publish('v1/devices/me/telemetry', json.dumps({'motorState': state, 'aiActive': False}), qos=1)
                print('Motor command:', 'run' if state else 'stop', flush=True)
                response = state
            elif method in ('getMotor', 'getValue'):
                response = motor_state
            else:
                raise ValueError('Unsupported method')
        except (ValueError, KeyError, TypeError, RuntimeError, serial.SerialException):
            response = {'error': 'Invalid request or YoloUNO unavailable'}
            print('RPC rejected: invalid request or YoloUNO unavailable.', flush=True)
        request_id = message.topic.rsplit('/', 1)[-1]
        c.publish('v1/devices/me/rpc/response/' + request_id, json.dumps(response), qos=1)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    motor = serial.Serial(MOTOR_PORT, 115200, timeout=1)
    time.sleep(2)
    set_motor(False)
    motor.write(b'?')
    motor.flush()
    print('YoloUNO connected; motor stop command sent.', flush=True)
    local_dashboard.start(sys.modules[__name__])
    print('Local dashboard: http://127.0.0.1:8765', flush=True)
    client.connect('app.coreiot.io', 1883, keepalive=60)
    client.loop_start()
    sensor = None
    last_upload = 0.0
    try:
        while True:
            sync_motor_feedback()
            if sensor is None:
                try:
                    sensor = serial.Serial(SENSOR_PORT, 115200, timeout=1)
                    time.sleep(5)
                    print('MPU6050 serial connected.', flush=True)
                except serial.SerialException:
                    print('Waiting for sensor on COM6...', flush=True)
                    time.sleep(10)
                    continue
            try:
                sample_start = time.monotonic()
                sensor.reset_input_buffer()
                sensor.write(b'Status 8\n')
                deadline = time.monotonic() + 5
                measurement = None
                while time.monotonic() < deadline:
                    line = sensor.readline().decode('utf-8', errors='replace')
                    marker = line.find('{"StatusSNS"')
                    if marker >= 0:
                        try:
                            measurement = json.loads(line[marker:])['StatusSNS'].get('MPU6050')
                        except (ValueError, KeyError, TypeError):
                            continue
                        break
                if measurement and all(k in measurement for k in KEYS):
                    latest_sensor = {k: measurement[k] for k in KEYS}
                    latest_sensor_time = time.monotonic()
                    with lock:
                        try:
                            if motor_state and sample_start >= ai_ready_at:
                                result = detector.detect(latest_sensor)
                            else:
                                result = None
                            if result is not None:
                                latest_detection = result
                                record_detection(result, latest_sensor)
                                if client.is_connected():
                                    client.publish('v1/devices/me/telemetry', json.dumps({**result, 'aiActive': True}), qos=1)
                        except (OSError, ValueError, KeyError, TypeError) as exc:
                            latest_detection = None
                            print('AI model unavailable:', type(exc).__name__, flush=True)
                    if client.is_connected() and latest_sensor_time - last_upload >= 5:
                        upload = client.publish('v1/devices/me/telemetry', json.dumps(latest_sensor), qos=1)
                        if upload.rc == mqtt.MQTT_ERR_SUCCESS:
                            last_upload = latest_sensor_time
                else:
                    with lock:
                        detector.reset()
                        latest_detection = None
                    print('No complete MPU6050 response.', flush=True)
            except (serial.SerialException, OSError):
                print('Sensor disconnected; waiting for reconnect.', flush=True)
                try: sensor.close()
                except serial.SerialException: pass
                sensor = None
                with lock:
                    detector.reset()
                    latest_detection = None
            time.sleep(max(0, 1 - (time.monotonic() - sample_start)))
    finally:
        try: set_motor(False)
        except (RuntimeError, serial.SerialException): pass
        client.disconnect()
        client.loop_stop()
        if sensor: sensor.close()
        motor.close()

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nStopped.')
    except serial.SerialException:
        print('Cannot open YoloUNO COM5. Close Serial Monitor and check USB.')
    except OSError:
        print('Network error connecting to CoreIOT; check network access.')
