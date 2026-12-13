import getpass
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
latest_sensor = None
latest_sensor_time = 0.0
latest_detection = None
mqtt_client = None

def set_motor(state):
    global motor_state, latest_detection
    with lock:
        if motor is None or not motor.is_open:
            raise RuntimeError('YoloUNO serial unavailable')
        motor.write(b'1' if state else b'0')
        motor.flush()
        motor_state = state
        latest_detection = None
    return state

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
    print('YoloUNO connected; motor stop command sent.', flush=True)
    local_dashboard.start(sys.modules[__name__])
    print('Local dashboard: http://127.0.0.1:8765', flush=True)
    client.connect('app.coreiot.io', 1883, keepalive=60)
    client.loop_start()
    sensor = None
    try:
        while True:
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
                    try:
                        latest_detection = detector.detect(latest_sensor) if motor_state else None
                        if latest_detection and client.is_connected():
                            client.publish('v1/devices/me/telemetry', json.dumps({**latest_detection, 'aiActive': True}), qos=1)
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        latest_detection = None
                        print('AI model unavailable:', type(exc).__name__, flush=True)
                if measurement and all(k in measurement for k in KEYS) and client.is_connected():
                    result = client.publish('v1/devices/me/telemetry', json.dumps({k: measurement[k] for k in KEYS}), qos=1)
                    result.wait_for_publish(timeout=5)
                    print('MPU6050 telemetry:', 'sent' if result.is_published() else 'not acknowledged', flush=True)
                elif not measurement:
                    print('No MPU6050 response.', flush=True)
            except (serial.SerialException, OSError):
                print('Sensor disconnected; waiting for reconnect.', flush=True)
                try: sensor.close()
                except serial.SerialException: pass
                sensor = None
            time.sleep(5)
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
