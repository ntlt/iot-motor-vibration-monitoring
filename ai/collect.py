import argparse
import csv
import json
import time
from pathlib import Path
import serial

KEYS = ('AccelXAxis', 'AccelYAxis', 'AccelZAxis', 'GyroXAxis', 'GyroYAxis', 'GyroZAxis')

def main():
    parser = argparse.ArgumentParser(description='Collect MPU6050 samples from Tasmota over USB.')
    parser.add_argument('--port', default='COM6')
    parser.add_argument('--output', required=True)
    parser.add_argument('--count', type=int, default=150)
    parser.add_argument('--interval', type=float, default=1.0)
    args = parser.parse_args()
    if args.count < 1 or args.interval < 0.5:
        parser.error('count must be positive and interval must be >= 0.5 seconds')
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    print('Keep the sensor fixed; do not move it between training and testing.', flush=True)
    with serial.Serial(args.port, 115200, timeout=1) as device, path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=('timestamp',) + KEYS)
        writer.writeheader()
        time.sleep(5)
        count = 0
        while count < args.count:
            device.reset_input_buffer()
            device.write(b'Status 8\n')
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                line = device.readline().decode('utf-8', errors='replace')
                i = line.find('{"StatusSNS"')
                if i < 0: continue
                try:
                    data = json.loads(line[i:])['StatusSNS']['MPU6050']
                    row = {k: float(data[k]) for k in KEYS}
                except (ValueError, KeyError, TypeError):
                    continue
                writer.writerow({'timestamp': time.time(), **row})
                f.flush()
                count += 1
                print('Collected', count, '/', args.count, flush=True)
                break
            else:
                print('No sensor response; retrying.', flush=True)
            time.sleep(args.interval)
    print('Saved', path)

if __name__ == '__main__':
    try: main()
    except KeyboardInterrupt: print('\nStopped.')
