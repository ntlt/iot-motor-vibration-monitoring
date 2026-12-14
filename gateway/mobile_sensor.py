"""Show live Tasmota MPU6050 readings on mobile without a motor gateway."""
import argparse
import json
import os
import threading
import time

import serial
import local_dashboard


class SensorGateway:
    def __init__(self):
        self.sensor = None
        self.updated_at = 0.0
        self.lock = threading.Lock()

    def local_status(self):
        with self.lock:
            return {'motorAvailable': False, 'motorState': False,
                    'sensor': self.sensor, 'sensorFresh': time.monotonic() - self.updated_at < 10,
                    'detection': None}

    def recent_events(self):
        return []

    def local_motor_command(self, state):
        raise RuntimeError('Motor is not connected in sensor-only mode')

    def read_sensor(self, port):
        while True:
            try:
                with serial.Serial(port, 115200, timeout=1) as device:
                    print(f'Sensor connected on {port}', flush=True)
                    time.sleep(3)
                    while True:
                        device.reset_input_buffer()
                        device.write(b'Status 8\n')
                        deadline = time.monotonic() + 3
                        while time.monotonic() < deadline:
                            line = device.readline().decode('utf-8', errors='replace')
                            start = line.find('{"StatusSNS"')
                            if start < 0:
                                continue
                            try:
                                sensor = json.loads(line[start:])['StatusSNS']['MPU6050']
                            except (ValueError, KeyError, TypeError):
                                continue
                            with self.lock:
                                self.sensor = sensor
                                self.updated_at = time.monotonic()
                            print('MPU6050 data received', flush=True)
                            break
                        time.sleep(1)
            except serial.SerialException as exc:
                print(f'Sensor unavailable: {exc}', flush=True)
                time.sleep(5)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', default='COM6')
    args = parser.parse_args()
    os.environ['MOBILE_DASHBOARD'] = '1'
    gateway = SensorGateway()
    local_dashboard.start(gateway)
    threading.Thread(target=gateway.read_sensor, args=(args.port,), daemon=True).start()
    print('Mobile sensor dashboard listening on port 8766', flush=True)
    threading.Event().wait()
