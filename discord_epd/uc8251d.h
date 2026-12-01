/*
 * UC8251D 152x296 1bpp driver for MindReset Quote/0
 * Ported from the verified quote0-bad-apple C/Rust driver.
 * Pinout: SCK=10 MOSI=7 CS=6 DC=5 RST=4 BUSY=3 VIN=20
 * Frame: 5624 bytes, row-major, MSB-first, 1=white 0=black.
 */
#pragma once
#include <Arduino.h>
#include <SPI.h>
#include "lut.h"

#define PIN_SCK   10
#define PIN_MOSI  7
#define PIN_CS    6
#define PIN_DC    5
#define PIN_RST   4
#define PIN_BUSY  3
#define PIN_VIN   20

#define EPD_WIDTH   152
#define EPD_HEIGHT  296
#define EPD_BUF_SIZE ((EPD_WIDTH * EPD_HEIGHT) / 8)   // 5624
#define BUSY_TIMEOUT_MS 5000
#define BORDER_WHITE 0x97

class UC8251D {
public:
  static inline void init() {
    pinMode(PIN_CS, OUTPUT);   digitalWrite(PIN_CS, HIGH);
    pinMode(PIN_DC, OUTPUT);   digitalWrite(PIN_DC, HIGH);
    pinMode(PIN_RST, OUTPUT);  digitalWrite(PIN_RST, HIGH);
    pinMode(PIN_BUSY, INPUT_PULLUP);
    pinMode(PIN_VIN, OUTPUT);  digitalWrite(PIN_VIN, HIGH);
    SPI.begin(PIN_SCK, -1, PIN_MOSI, PIN_CS);
    SPI.setFrequency(15000000);
    SPI.setBitOrder(MSBFIRST);
    SPI.setDataMode(SPI_MODE0);
    delay(10);
    resetPanel();
    if (!waitBusy()) Serial.println("[EPD] WARN busy timeout @ init");
    if (!powerOn())  Serial.println("[EPD] WARN busy timeout @ powerOn");
  }

  // Full refresh. frame must be EPD_BUF_SIZE bytes (1=white).
  static bool display(const uint8_t *frame) {
    digitalWrite(PIN_VIN, HIGH);
    resetPanel();
    if (!waitBusy()) return false;
    if (!powerOn())  return false;
    loadLut();
    cmd(0x10); writeFilled(0xFF);
    cmd(0x13); dataBulk(frame, EPD_BUF_SIZE);
    cmd(0x12);             // update
    delay(100);
    return waitBusy();
  }

  static void clear(bool white) {
    digitalWrite(PIN_VIN, HIGH);
    resetPanel();
    waitBusy();
    powerOn();
    loadLut();
    cmd(0x10); writeFilled(0xFF);
    cmd(0x13); writeFilled(white ? 0xFF : 0x00);
    cmd(0x12); delay(100); waitBusy();
  }

private:
  static inline void writeBus(const uint8_t *b, size_t len) {
    digitalWrite(PIN_CS, LOW);
    SPI.writeBytes(const_cast<uint8_t*>(b), len);
    digitalWrite(PIN_CS, HIGH);
  }
  static inline void cmd(uint8_t c)   { digitalWrite(PIN_DC, LOW);  writeBus(&c, 1); }
  static inline void data(uint8_t d)  { digitalWrite(PIN_DC, HIGH); writeBus(&d, 1); }
  static inline void dataBulk(const uint8_t *b, size_t n) { digitalWrite(PIN_DC, HIGH); writeBus(b, n); }

  static void resetPanel() {
    digitalWrite(PIN_RST, HIGH); delay(10);
    digitalWrite(PIN_RST, LOW);  delay(10);
    digitalWrite(PIN_RST, HIGH); delay(10);
  }
  static bool waitBusy() {
    unsigned long t = millis();
    while (digitalRead(PIN_BUSY) == LOW) {
      cmd(0x71); delay(10);
      if (millis() - t > BUSY_TIMEOUT_MS) return false;
    }
    return true;
  }
  static void loadLut() {
    cmd(0x20); dataBulk(LUT_GC + 0,   80);
    cmd(0x21); dataBulk(LUT_GC + 80,  56);
    cmd(0x22); dataBulk(LUT_GC + 136, 80);
    cmd(0x23); dataBulk(LUT_GC + 216, 80);
    cmd(0x24); dataBulk(LUT_GC + 296, 80);
  }
  static bool powerOn() {
    cmd(0x00); data(0xF3); data(0x0E);
    cmd(0x01); data(0x03); data(0x00); data(0x3F); data(0x3F); data(0x03);
    cmd(0x06); data(0x17); data(0x17); data(0x17);
    cmd(0x61); data(EPD_WIDTH); data(EPD_HEIGHT / 256); data(EPD_HEIGHT % 256);
    cmd(0x30); data(0x1B);
    cmd(0x60); data(0x22);
    cmd(0x82); data(0x00);
    cmd(0x03); data(0x10);
    cmd(0x50); data(BORDER_WHITE);
    cmd(0x04); delay(100);
    return waitBusy();
  }
  static void writeFilled(uint8_t v) {
    uint8_t fill[128]; memset(fill, v, sizeof(fill));
    size_t w = 0;
    while (w < EPD_BUF_SIZE) {
      size_t n = min(EPD_BUF_SIZE - w, sizeof(fill));
      dataBulk(fill, n); w += n;
    }
  }
};
