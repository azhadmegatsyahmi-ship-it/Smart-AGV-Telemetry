/*
  Smart AGV station (AGV-01) for Proteus
  Group A MB, FSB32104 IoT and Data Analytics, Week 9

  A0: potentiometer = battery state of charge (0-100 %)
  A1: potentiometer = obstacle distance (0-4000 mm)
  D13: LED on when SoC is below 20 % (dock request level)
  D12: LED on when an obstacle is closer than 500 mm

  Every 1 s the station prints one JSON line on the serial port (9600 baud):
    {"agv_id":"AGV-01","battery_soc":45,"obstacle_dist_mm":1200}
  The Python bridge adds v, station_id and ts (contract 1) and publishes it.
*/

const char* AGV_ID = "AGV-01";
const int SOC_PIN = A0;
const int DIST_PIN = A1;
const int LOW_SOC_LED = 13;
const int OBSTACLE_LED = 12;
const unsigned long PERIOD_MS = 1000;

unsigned long lastSend = 0;

void setup() {
  Serial.begin(9600);
  pinMode(LOW_SOC_LED, OUTPUT);
  pinMode(OBSTACLE_LED, OUTPUT);
}

void loop() {
  unsigned long now = millis();
  if (now - lastSend < PERIOD_MS) return;
  lastSend = now;

  int soc = map(analogRead(SOC_PIN), 0, 1023, 0, 100);
  long dist = map(analogRead(DIST_PIN), 0, 1023, 0, 4000);

  digitalWrite(LOW_SOC_LED, soc < 20 ? HIGH : LOW);
  digitalWrite(OBSTACLE_LED, dist < 500 ? HIGH : LOW);

  Serial.print("{\"agv_id\":\"");
  Serial.print(AGV_ID);
  Serial.print("\",\"battery_soc\":");
  Serial.print(soc);
  Serial.print(",\"obstacle_dist_mm\":");
  Serial.print(dist);
  Serial.println("}");
}
