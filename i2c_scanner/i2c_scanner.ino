/*
 * I2C 总线扫描器 - 诊断墨水屏接线
 *
 * 遍历 ESP32-C3 常见引脚组合，扫描 I2C 总线上所有应答的设备地址。
 * 如果 UNIT_GLASS 接好了，应能在某组引脚上看到 0x3D。
 * 如果扫不到任何设备，说明屏幕不是 I2C 接口（可能是 SPI）。
 */
#include <Arduino.h>
#include <Wire.h>

// ESP32-C3 可用 GPIO（排除 flash 占用的 12-17 等）
static const int pins[] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
static const int pinCount = sizeof(pins) / sizeof(pins[0]);

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n=== I2C Scanner (ESP32-C3) ===");
  Serial.println("扫描引脚组合 SDA/SCL ...");

  bool anyFound = false;

  for (int i = 0; i < pinCount; i++) {
    for (int j = 0; j < pinCount; j++) {
      if (i == j) continue;
      int sda = pins[i];
      int scl = pins[j];
      Wire.begin(sda, scl);
      int found = 0;
      for (int addr = 1; addr < 127; addr++) {
        Wire.beginTransmission(addr);
        uint8_t err = Wire.endTransmission();
        if (err == 0) {
          Serial.printf("  找到设备: SDA=%d SCL=%d ADDR=0x%02X\n", sda, scl, addr);
          found++;
          anyFound = true;
        }
      }
      Wire.end();
    }
  }

  if (!anyFound) {
    Serial.println("结果: 所有引脚组合均未发现 I2C 设备");
    Serial.println("=> 屏幕很可能不是 I2C 接口（UNIT_GLASS 假设不成立）");
  } else {
    Serial.println("扫描完成");
  }
}

void loop() {
  delay(1000);
}
