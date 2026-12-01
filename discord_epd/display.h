/*
 * 显示层抽象
 *
 * 把屏幕驱动隔离在这里，换屏时只需改这个文件 + config.h 的 DISPLAY_TYPE。
 * 当前实现：M5Stack UNIT_GLASS (2.9" I2C, 16x16 点阵 ASCII)。
 *
 * 用法参考官方示例，注意：每次更新一屏 = clear() -> 逐行 draw_string() -> show()
 */
#pragma once

#include <Arduino.h>
#include "config.h"

#if DISPLAY_TYPE == 1
  #include <Wire.h>
  #include <UNIT_GLASS.h>
  static UNIT_GLASS glass;
  #define GLASS_ADDR 0x3D
#endif

// UNIT_GLASS 2.9" 屏：16x16 点阵，一行约 16 个 ASCII 字符，行高 24px
#define LINE_CHARS 16

void display_init() {
#if DISPLAY_TYPE == 1
  Wire.begin(GLASS_SDA_PIN, GLASS_SCL_PIN);
  glass.begin(&Wire, GLASS_ADDR, GLASS_SDA_PIN, GLASS_SCL_PIN, GLASS_I2C_SPEED);
  glass.invert(0);
  glass.color_invert(0);
  glass.clear();
  glass.set_string_buffer("DISCD EPD READY");
  glass.draw_string(0, 0, 16, 1);
  glass.show();
  delay(100);
  Serial.println("[显示] UNIT_GLASS 初始化完成");
#else
  Serial.println("[显示] 仅调试模式，不驱动屏幕");
#endif
}

// 把字符串按 LINE_CHARS 截断/补齐为定长（点阵屏每行字数固定）
static String fitLine(String s) {
  s.replace("\r", " ");
  s.replace("\n", " ");
  while ((int)s.length() > LINE_CHARS) s = s.substring(0, LINE_CHARS);
  while ((int)s.length() < LINE_CHARS) s += " ";
  return s;
}

// 显示两行文本（y=0 和 y=24）
static void showTwoLines(const String& l0, const String& l1) {
  glass.clear();
  glass.set_string_buffer(fitLine(l0).c_str());
  glass.draw_string(0, 0, 16, 1);
  glass.set_string_buffer(fitLine(l1).c_str());
  glass.draw_string(0, 24, 16, 1);
  glass.show();
}

/*
 * 显示一条消息，分多屏轮播：
 *   屏1: #群组        / by 作者
 *   屏2~3: 消息内容（每行 16 字符，最多 2 行）
 */
void display_message(const String& guild, const String& author, const String& content) {
#if DISPLAY_TYPE == 1
  // 屏1：群组 + 作者
  showTwoLines("#" + guild, "by " + author);
  delay(2500);

  // 屏2~3：内容，每行 16 字符，共 2 行一屏
  String rest = content;
  int screens = 0;
  while (rest.length() > 0 && screens < 3) {
    String line1 = rest.substring(0, LINE_CHARS);
    rest = rest.substring(min((int)LINE_CHARS, (int)rest.length()));
    String line2 = "";
    if (rest.length() > 0) {
      line2 = rest.substring(0, LINE_CHARS);
      rest = rest.substring(min((int)LINE_CHARS, (int)rest.length()));
    }
    showTwoLines(line1, line2);
    delay(2500);
    screens++;
  }
#else
  Serial.println("[显示] " + guild + " / " + author + ": " + content);
#endif
}

// 显示错误/状态提示
void display_status(const String& text) {
#if DISPLAY_TYPE == 1
  glass.clear();
  glass.set_string_buffer(fitLine(text).c_str());
  glass.draw_string(0, 0, 16, 1);
  glass.show();
#else
  Serial.println("[状态] " + text);
#endif
}
