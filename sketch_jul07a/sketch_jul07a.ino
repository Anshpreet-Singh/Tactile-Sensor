#include <Wire.h>
#include <WiFi.h>
#include <WiFiUdp.h>

// ---------- CONFIG ----------
const char* WIFI_SSID     = "IITGN-ROBOTICS";
const char* WIFI_PASSWORD = "88151540";
const char* LAPTOP_IP     = "192.168.0.134";
const uint16_t UDP_PORT   = 4210;

#define SDA_PIN 21
#define SCL_PIN 22

#define MLX_ADDR_1 0x0C
#define MLX_ADDR_2 0x0D

#define CMD_SM 0x3E
#define CMD_RM 0x4E

WiFiUDP udp;

bool mlx_startMeasurement(uint8_t addr) {
  Wire.beginTransmission(addr);
  Wire.write(CMD_SM);
  return (Wire.endTransmission() == 0);
}

bool mlx_readMeasurement(uint8_t addr, int16_t &x, int16_t &y, int16_t &z) {
  for (int i = 0; i < 50; i++) {
    Wire.beginTransmission(addr);
    Wire.write(CMD_RM);
    if (Wire.endTransmission() == 0) {
      uint8_t n = Wire.requestFrom((int)addr, 7);
      if (n < 7) return false;

      Wire.read(); // status byte, discarded
      uint8_t xh = Wire.read(), xl = Wire.read();
      uint8_t yh = Wire.read(), yl = Wire.read();
      uint8_t zh = Wire.read(), zl = Wire.read();

      x = (int16_t)((xh << 8) | xl);
      y = (int16_t)((yh << 8) | yl);
      z = (int16_t)((zh << 8) | zl);
      return true;
    }
    delay(5);
  }
  return false;
}

bool readSensor(uint8_t addr, int16_t &x, int16_t &y, int16_t &z) {
  if (!mlx_startMeasurement(addr)) return false;
  return mlx_readMeasurement(addr, x, y, z);
}

void connectWiFi() {
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(300);
    Serial.print(".");
  }
  Serial.println("\nConnected! ESP32 IP: " + WiFi.localIP().toString());
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);
  connectWiFi();
  Serial.println("MLX90393 x2 ready");
}

void loop() {
  int16_t x1, y1, z1, x2, y2, z2;
  bool ok1 = readSensor(MLX_ADDR_1, x1, y1, z1);
  bool ok2 = readSensor(MLX_ADDR_2, x2, y2, z2);

  char packet[96];
  snprintf(packet, sizeof(packet), "%d,%d,%d,%d,%d,%d",
           ok1 ? x1 : -9999, ok1 ? y1 : -9999, ok1 ? z1 : -9999,
           ok2 ? x2 : -9999, ok2 ? y2 : -9999, ok2 ? z2 : -9999);

  udp.beginPacket(LAPTOP_IP, UDP_PORT);
  udp.print(packet);
  udp.endPacket();

  Serial.println(packet);
  delay(100);
}
