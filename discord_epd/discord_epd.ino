/*
 * Discord 墨水屏接收器 - ESP32-C3 (MindReset Quote/0, UC8251D 152x296)
 *
 * 瘦客户端架构:
 *   PC 端 bot.py 收 Discord 消息 -> PIL 渲染成 5624 字节单色帧(中文OK)
 *   ESP32 连 WiFi -> 轮询 GET /frame?since=N -> 收到新帧直接刷屏
 *
 * 编译: arduino-cli compile --fqbn "esp32:esp32:esp32c3:CDCOnBoot=cdc"
 */
#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include "config.h"
#include "uc8251d.h"

static uint8_t frame[EPD_BUF_SIZE];
static uint32_t lastSeq = 0;
static bool wifiReady = false;

#if DEMO_MODE
  #include "demo_frame.h"   // 内置示例帧(5624 字节)
#endif

static void fillWhite() { memset(frame, 0xFF, EPD_BUF_SIZE); }

// 极简 5x7 ASCII 点阵，仅用于网络状态提示(中文提示帧由服务端生成)
static const uint8_t FONT[][5] = {
  {0x00,0x00,0x00,0x00,0x00},{0x3E,0x51,0x49,0x45,0x3E},{0x00,0x42,0x7F,0x40,0x00},
  {0x42,0x61,0x51,0x49,0x46},{0x21,0x41,0x45,0x4B,0x31},{0x18,0x14,0x12,0x7F,0x10},
  {0x27,0x45,0x45,0x45,0x39},{0x01,0x71,0x09,0x05,0x03},{0x36,0x49,0x49,0x49,0x36},
  {0x06,0x49,0x49,0x29,0x1E},{0x00,0x36,0x36,0x00,0x00},{0x00,0x56,0x36,0x00,0x00},
  {0x08,0x14,0x22,0x41,0x00},{0x14,0x14,0x14,0x14,0x14},{0x00,0x41,0x22,0x14,0x08},
  {0x02,0x01,0x51,0x09,0x06},{0x32,0x49,0x79,0x41,0x3E},{0x7F,0x09,0x09,0x09,0x7F},
  {0x3E,0x41,0x41,0x41,0x22},{0x7F,0x41,0x41,0x22,0x1C},{0x3E,0x41,0x41,0x49,0x7A},
  {0x7F,0x09,0x09,0x09,0x7E},{0x00,0x00,0x7F,0x00,0x00},{0x00,0x00,0x00,0x00,0x00},
};
static int chIndex(char c) {
  if (c >= 'A' && c <= 'Z') return 1 + (c - 'A');
  if (c >= 'a' && c <= 'z') return 1 + (c - 'a');
  if (c >= '0' && c <= '9') return 27 + (c - '0');
  if (c == ' ') return 0;
  if (c == '.') return 24;
  if (c == ':') return 10;
  if (c == '/') return 25;
  return 0;
}
// 在 152x296 缓冲里画横排文本: 每行沿 y，字符沿 x(0..151, 约 18 字符)
static void drawText(const char *s, int yStart) {
  int cx = 6, cy = yStart;
  for (const char *p = s; *p; ++p) {
    int idx = chIndex(*p);
    if (idx >= (int)(sizeof(FONT)/sizeof(FONT[0]))) idx = 0;
    for (int row = 0; row < 7; ++row) {
      uint8_t bits = FONT[idx][row];
      for (int col = 0; col < 5; ++col) {
        if (bits & (1 << (4 - col))) {
          int X = cx + col, Y = cy + row;
          if (X < EPD_WIDTH && Y < EPD_HEIGHT)
            frame[Y * (EPD_WIDTH/8) + (X/8)] &= ~(1 << (7 - (X%8)));
        }
      }
    }
    cx += 6;
    if (cx > EPD_WIDTH - 6) { cx = 6; cy += 10; }
  }
}
static void showStatus(const char *l1, const char *l2, const char *l3) {
  fillWhite();
  drawText(l1, 16);
  drawText(l2, 40);
  drawText(l3, 64);
}

// ---------- WiFi ----------
static void scanNetworks() {
  Serial.println("[WiFi] 扫描网络...");
  int n = WiFi.scanNetworks();
  if (n < 0) { Serial.println("[WiFi] 扫描失败"); return; }
  Serial.printf("[WiFi] 发现 %d 个网络:\n", n);
  bool targetFound = false;
  for (int i = 0; i < n && i < 25; ++i) {
    bool isTarget = WiFi.SSID(i) == WIFI_SSID;
    if (isTarget) targetFound = true;
    Serial.printf("  %2d. %-30s %3d dBm%s\n", i + 1, WiFi.SSID(i).c_str(),
                  WiFi.RSSI(i), isTarget ? "  <== TARGET" : "");
  }
  Serial.printf("[WiFi] 目标热点%s\n", targetFound ? "可见(是2.4G)" : "不可见! 可能是5GHz或未开启");
  WiFi.scanDelete();
}

static void startWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(true);
  delay(300);
  scanNetworks();
  Serial.printf("[WiFi] 连接: %s\n", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

static bool checkWiFi() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiReady) {
      wifiReady = true;
      Serial.printf("[WiFi] 已连接! IP=%s\n", WiFi.localIP().toString().c_str());
    }
    return true;
  }
  if (wifiReady) { wifiReady = false; Serial.println("[WiFi] 断开"); }
  return false;
}

// ---------- HTTP 拉帧 ----------
static void pollFrame() {
  HTTPClient http;
  String url = String("http://") + SERVER_HOST + ":" + SERVER_PORT +
               "/frame?since=" + String(lastSeq);
  http.begin(url);
  http.setTimeout(8000);
  int code = http.GET();
  if (code == 200) {
    int len = http.getSize();
    String seqH = http.header("X-Seq");
    uint32_t newSeq = seqH.length() ? seqH.toInt() : lastSeq + 1;
    if (len == EPD_BUF_SIZE) {
      WiFiClient *stream = http.getStreamPtr();
      int got = 0; unsigned long t = millis();
      while (got < EPD_BUF_SIZE && millis() - t < 10000) {
        int n = stream->readBytes(frame + got, EPD_BUF_SIZE - got);
        if (n > 0) { got += n; t = millis(); }
        else if (!stream->connected()) break;
        else delay(5);
      }
      http.end();
      if (got == EPD_BUF_SIZE) {
        Serial.printf("[帧] 收到 #%u 刷屏中...\n", newSeq);
        unsigned long t0 = millis();
        bool ok = UC8251D::display(frame);
        Serial.printf("[帧] 刷屏%s %lums\n", ok ? "OK" : "FAIL", millis() - t0);
        if (ok) lastSeq = newSeq;
      } else {
        Serial.printf("[帧] 不完整 %d/%d\n", got, EPD_BUF_SIZE);
      }
    } else {
      Serial.printf("[帧] 尺寸异常 %d (期望 %d)\n", len, EPD_BUF_SIZE);
      http.end();
    }
  } else if (code == 204) {
    http.end();
  } else {
    Serial.printf("[HTTP] GET %d\n", code);
    http.end();
  }
}

// ---------- 主程序 ----------
void setup() {
  Serial.begin(SERIAL_BAUD);
  delay(300);
  Serial.println("\n=== Discord EPD (Quote/0 UC8251D) ===");
  UC8251D::init();
  Serial.println("[EPD] 初始化完成");

#if DEMO_MODE
  Serial.println("[模式] 演示 - 内置中文卡片");
  UC8251D::display(demo_frame);
#else
  Serial.println("[模式] 正常 - 连接中间服务");
  showStatus("Quote0", "CONNECTING...", "Please wait");
  UC8251D::display(frame);
  startWiFi();

  unsigned long t = millis();
  while (millis() - t < 35000 && !checkWiFi()) {
    static unsigned long lastRetry = 0;
    if (millis() - lastRetry > 6000) {
      lastRetry = millis();
      wl_status_t st = WiFi.status();
      if (st == WL_DISCONNECTED || st == WL_CONNECT_FAILED || st == WL_NO_SSID_AVAIL) {
        WiFi.disconnect(true); delay(200);
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        Serial.printf("[WiFi] 重连(状态%d)\n", (int)st);
      } else {
        Serial.printf("[WiFi] 等待(状态%d)\n", (int)st);
      }
    }
    delay(200);
  }
  if (!wifiReady) {
    Serial.println("[WiFi] 超时 - 显示离线提示");
    showStatus("NO WIFI", "CHECK 2.4GHz", "SSID/PASS");
    UC8251D::display(frame);
  }
#endif
}

void loop() {
#if DEMO_MODE
  delay(1000);
#else
  if (!checkWiFi()) {
    static unsigned long lastRetry = 0;
    if (millis() - lastRetry > 12000) {
      lastRetry = millis();
      Serial.println("[WiFi] 重连...");
      WiFi.disconnect(true); delay(200);
      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    }
    delay(300);
    return;
  }
  static unsigned long lastPoll = 0;
  if (millis() - lastPoll < POLL_INTERVAL_MS) { delay(200); return; }
  lastPoll = millis();
  pollFrame();
#endif
}
