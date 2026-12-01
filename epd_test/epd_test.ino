/*
 * Quote/0 EPD hardware test - UC8251D 152x296 1bpp
 * Pinout from quote0-bad-apple (known-good on this exact hardware):
 *   SCK=10 MOSI=7 CS=6 DC=5 RST=4 BUSY=3 VIN(power)=20
 * Shows full black -> full white -> checkerboard to prove the panel works.
 */
#include <Arduino.h>
#include <SPI.h>

// ---- Pinout (Quote/0 hardware, from verified driver) ----
#define PIN_SCK   10
#define PIN_MOSI  7
#define PIN_CS    6
#define PIN_DC    5
#define PIN_RST   4
#define PIN_BUSY  3
#define PIN_VIN   20

#define EPD_WIDTH   152
#define EPD_HEIGHT  296
#define BUF_SIZE    ((EPD_WIDTH * EPD_HEIGHT) / 8)   // 5616
#define BUSY_TIMEOUT_MS 5000
#define BORDER_WHITE 0x97

#include "lut.h"
#include "demo_frame.h"

static uint8_t framebuf[BUF_SIZE];
static_assert(BUF_SIZE == 5624, "buffer size mismatch");

// ---- low level ----
static inline void epd_cs_low()  { digitalWrite(PIN_CS, LOW); }
static inline void epd_cs_high() { digitalWrite(PIN_CS, HIGH); }
static inline void epd_dc_cmd()  { digitalWrite(PIN_DC, LOW); }
static inline void epd_dc_data() { digitalWrite(PIN_DC, HIGH); }

static void write_bus(const uint8_t *b, size_t len) {
  epd_cs_low();
  SPI.writeBytes(const_cast<uint8_t*>(b), len);
  epd_cs_high();
}
static void cmd(uint8_t c)            { epd_dc_cmd();  write_bus(&c, 1); }
static void data(uint8_t d)           { epd_dc_data(); write_bus(&d, 1); }
static void data_bulk(const uint8_t *b, size_t len) { epd_dc_data(); write_bus(b, len); }

static void reset_panel() {
  digitalWrite(PIN_RST, HIGH); delay(10);
  digitalWrite(PIN_RST, LOW);  delay(10);
  digitalWrite(PIN_RST, HIGH); delay(10);
}

static bool wait_busy() {
  unsigned long start = millis();
  while (digitalRead(PIN_BUSY) == LOW) {
    cmd(0x71);
    delay(10);
    if (millis() - start > BUSY_TIMEOUT_MS) return false;
  }
  return true;
}

static void load_lut() {
  cmd(0x20); data_bulk(LUT_GC + 0,   80);
  cmd(0x21); data_bulk(LUT_GC + 80,  56);
  cmd(0x22); data_bulk(LUT_GC + 136, 80);
  cmd(0x23); data_bulk(LUT_GC + 216, 80);
  cmd(0x24); data_bulk(LUT_GC + 296, 80);
}

static bool power_on() {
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
  return wait_busy();
}

static void write_filled_plane(uint8_t v) {
  uint8_t fill[128];
  memset(fill, v, sizeof(fill));
  size_t written = 0;
  while (written < BUF_SIZE) {
    size_t n = min(BUF_SIZE - written, sizeof(fill));
    data_bulk(fill, n);
    written += n;
  }
}

static bool epd_init() {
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
  reset_panel();
  if (!wait_busy()) { Serial.println("BUSY timeout @ init"); return false; }
  if (!power_on())  { Serial.println("BUSY timeout @ power_on"); return false; }
  return true;
}

// Full refresh: old plane = 0xFF, new plane = frame (1=white, 0=black)
static bool epd_display(const uint8_t *frame) {
  digitalWrite(PIN_VIN, HIGH);
  reset_panel();
  if (!wait_busy()) return false;
  if (!power_on())  return false;
  load_lut();
  cmd(0x10); write_filled_plane(0xFF);
  cmd(0x13); data_bulk(frame, BUF_SIZE);
  cmd(0x12);              // update
  delay(100);
  return wait_busy();
}

static void fill_solid(uint8_t v) { memset(framebuf, v, BUF_SIZE); }

// 8px checkerboard
static void fill_checkerboard() {
  const size_t ROW = EPD_WIDTH / 8;
  for (int y = 0; y < EPD_HEIGHT; y++) {
    for (size_t xb = 0; xb < ROW; xb++) {
      uint8_t byte = 0;
      for (int bit = 0; bit < 8; bit++) {
        int x = xb * 8 + bit;
        if (((x / 8) + (y / 8)) % 2 == 0) byte |= 1 << (7 - bit);
      }
      framebuf[y * ROW + xb] = byte;
    }
  }
}

// Big stripes (alternating 16px black/white vertical bands)
static void fill_stripes() {
  const size_t ROW = EPD_WIDTH / 8;
  for (int y = 0; y < EPD_HEIGHT; y++) {
    for (size_t xb = 0; xb < ROW; xb++) {
      int x = xb * 8;
      bool black = ((x / 16) % 2 == 0);
      framebuf[y * ROW + xb] = black ? 0x00 : 0xFF;
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n=== Quote/0 EPD Test ===");
  Serial.printf("BUF_SIZE=%d, LUT=%d\n", BUF_SIZE, sizeof(LUT_GC));

  if (!epd_init()) {
    Serial.println("EPD INIT FAILED - check wiring/pins");
    while (1) delay(1000);
  }
  Serial.println("EPD init OK");

  // Phase 1: all black
  fill_solid(0x00);
  Serial.println("Showing: BLACK");
  epd_display(framebuf);
  delay(3000);

  // Phase 2: all white
  fill_solid(0xFF);
  Serial.println("Showing: WHITE");
  epd_display(framebuf);
  delay(3000);

  // Phase 3: checkerboard
  fill_checkerboard();
  Serial.println("Showing: CHECKERBOARD");
  epd_display(framebuf);
  delay(3000);

  // Phase 4: stripes
  fill_stripes();
  Serial.println("Showing: STRIPES");
  epd_display(framebuf);
  delay(2000);

  // Phase 5: Discord message card (the real goal)
  Serial.println("Showing: DISCORD CARD");
  epd_display(demo_frame);
  Serial.println("Test cycle done. Panel now shows Discord card.");
}

void loop() {
  delay(1000);
}
