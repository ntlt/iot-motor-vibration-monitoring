#include <Arduino.h>

// YoloUNO D8 and D7 control L298N MOTOR B (IN3 and IN4).
constexpr int MOTOR_IN3 = 17;
constexpr int MOTOR_IN4 = 10;

void stopMotor() {
  digitalWrite(MOTOR_IN3, LOW);
  digitalWrite(MOTOR_IN4, LOW);
}

void setup() {
  digitalWrite(MOTOR_IN3, LOW);
  digitalWrite(MOTOR_IN4, LOW);
  pinMode(MOTOR_IN3, OUTPUT);
  pinMode(MOTOR_IN4, OUTPUT);
  stopMotor();
  Serial.begin(115200);
  Serial.println("Motor stopped. Send 1 to run or 0 to stop.");
}

void loop() {
  if (Serial.available()) {
    const char command = Serial.read();
    if (command == '1') {
      digitalWrite(MOTOR_IN4, LOW);
      digitalWrite(MOTOR_IN3, HIGH);
      Serial.println("Motor run");
    } else if (command == '0') {
      stopMotor();
      Serial.println("Motor stopped");
    }
  }
}
