#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <WiFi.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <Preferences.h>
#include <Wire.h>
#include <time.h>
#include "board_config.h"

// ==================== 顯示同觸控 ====================
class LGFX : public lgfx::LGFX_Device {
  lgfx::Panel_ST7789 _panel_instance;
  lgfx::Bus_SPI _bus_instance;
  lgfx::Light_PWM _light_instance;
  lgfx::Touch_CST816S _touch_instance;

 public:
  LGFX() {
    {
      auto cfg = _bus_instance.config();
      cfg.spi_host = SPI3_HOST;
      cfg.spi_mode = 0;
      cfg.freq_write = 24000000;
      cfg.pin_sclk = kDisplayClock;
      cfg.pin_mosi = kDisplayMosi;
      cfg.pin_miso = -1;
      cfg.pin_dc = kDisplayDataCommand;
      _bus_instance.config(cfg);
      _panel_instance.setBus(&_bus_instance);
    }
    {
      auto cfg = _panel_instance.config();
      cfg.pin_cs = kDisplayChipSelect;
      cfg.pin_rst = kSharedReset;
      cfg.pin_busy = -1;
      cfg.panel_width = kPanelWidth;
      cfg.panel_height = kPanelHeight;
      cfg.offset_x = 0;
      cfg.offset_y = 0;
      cfg.invert = true;
      _panel_instance.config(cfg);
    }
    {
      // 背光 active-low：LOW 先會亮
      auto cfg = _light_instance.config();
      cfg.pin_bl = kBacklight;
      cfg.invert = true;
      cfg.freq = 400;
      cfg.pwm_channel = 7;
      _light_instance.config(cfg);
      _panel_instance.setLight(&_light_instance);
    }
    {
      auto cfg = _touch_instance.config();
      cfg.x_min = 0;
      cfg.x_max = kPanelWidth - 1;
      cfg.y_min = 0;
      cfg.y_max = kPanelHeight - 1;
      cfg.bus_shared = false;
      cfg.offset_rotation = 0;
      cfg.i2c_port = 0;
      cfg.i2c_addr = kTouchAddress;
      cfg.pin_sda = kTouchSda;
      cfg.pin_scl = kTouchScl;
      cfg.pin_int = -1;  // 輪詢較穩：GPIO36 無上拉，INT 亦會令 CST816 準確度變差
      cfg.pin_rst = -1;  // 同螢幕共用 GPIO 2，初始化時一齊 reset
      cfg.freq = 400000;
      _touch_instance.config(cfg);
      _panel_instance.setTouch(&_touch_instance);
    }
    setPanel(&_panel_instance);
  }
};

LGFX lcd;
Preferences prefs;

constexpr int kScreenW = 320;
constexpr int kScreenH = 240;

enum UiState {
  ST_BOOT,
  ST_CONNECTING,
  ST_CLOCK,
  ST_WIFI_LIST,
  ST_WIFI_PASSWORD,
  ST_FAILED,
  ST_TOUCH_TEST
};

UiState ui_state = ST_BOOT;
UiState last_drawn = static_cast<UiState>(-1);

String saved_ssid;
String saved_pass;
String pending_ssid;
String password_buf;

int scan_count = 0;
int list_offset = 0;
int list_selected = -1;
constexpr int kVisibleRows = 5;

bool wifi_connected = false;
bool ntp_ready = false;
unsigned long connect_started = 0;
unsigned long last_clock_update = 0;
unsigned long last_touch_ms = 0;
bool touch_held = false;
int pressed_ctl = -1;
bool last_key = true;
bool needs_full_redraw = true;
bool use_keyboard = false;
bool portal_active = false;
bool portal_got_password = false;
int last_ap_clients = -1;

enum KbMode { KB_ABC_LOWER, KB_ABC_UPPER, KB_DIGITS };
KbMode kb_mode = KB_ABC_LOWER;
bool t9_has_pending = false;
int t9_pending_key = -1;
int t9_pending_idx = 0;
char t9_pending_char = 0;
unsigned long t9_pending_ms = 0;
bool t9_symbol_picker = false;
int t9_held_key = -1;
unsigned long t9_key_down_ms = 0;
bool t9_long_fired = false;
constexpr unsigned long kT9CommitMs = 800;
constexpr unsigned long kT9LongPressMs = 650;
bool scan_in_progress = false;
unsigned long last_sleep_kick = 0;

UiState ttest_back = ST_CLOCK;
int ttest_min_mx = 9999, ttest_max_mx = -1;
int ttest_min_my = 9999, ttest_max_my = -1;
int ttest_min_rx = 9999, ttest_max_rx = -1;
int ttest_min_ry = 9999, ttest_max_ry = -1;
int ttest_prev_x = -1, ttest_prev_y = -1;
int ttest_last_mx = -1, ttest_last_my = -1;
int ttest_last_rx = -1, ttest_last_ry = -1;
bool ttest_down = false;

WebServer web(80);
DNSServer dns;
constexpr char kApName[] = "NiceMCU-Setup";

void stopConfigPortal();
void startConfigPortal();
void applyPasswordAndConnect();
void cancelScan();
void pollScan();
void kickTouchAutoSleep();
void redraw();
void enterTouchTest();
void drawTouchTest();
void updateTouchTest();
void resetT9();
void pollT9();
void commitT9Pending();

struct Button {
  int x, y, w, h;
  const char *label;
};

bool hit(const Button &b, int x, int y) {
  const int pad = 10;
  return x >= b.x - pad && x < b.x + b.w + pad && y >= b.y - pad && y < b.y + b.h + pad;
}

void loadWifi() {
  prefs.begin("wifi", true);
  saved_ssid = prefs.getString("ssid", "");
  saved_pass = prefs.getString("pass", "");
  prefs.end();
}

void saveWifi(const String &ssid, const String &pass) {
  prefs.begin("wifi", false);
  prefs.putString("ssid", ssid);
  prefs.putString("pass", pass);
  prefs.end();
  saved_ssid = ssid;
  saved_pass = pass;
}

void startNtp() {
  configTime(8 * 3600, 0, "pool.ntp.org", "time.nist.gov");
  ntp_ready = false;
}

void beginConnect(const String &ssid, const String &pass) {
  stopConfigPortal();
  cancelScan();
  wifi_connected = false;
  ntp_ready = false;
  ui_state = ST_CONNECTING;
  needs_full_redraw = true;
  connect_started = millis();
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.disconnect(false, false);
  delay(50);
  WiFi.begin(ssid.c_str(), pass.c_str());
  Serial.printf("Connecting to %s\n", ssid.c_str());
}

void cancelScan() {
  if (scan_in_progress) {
    WiFi.scanDelete();
    scan_in_progress = false;
  }
}

void startScan() {
  stopConfigPortal();
  cancelScan();
  ui_state = ST_WIFI_LIST;
  needs_full_redraw = true;
  list_offset = 0;
  list_selected = -1;
  pending_ssid = "";
  password_buf = "";
  use_keyboard = false;
  resetT9();
  scan_count = 0;
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(false, false);
  WiFi.scanDelete();
  // 同步掃描會堵住 loop 大約 3 秒（13 個頻道 × 300ms），掣就好似撳唔到。
  // 改用非同步：畫面即刻顯示「正在掃描」，結果喺 pollScan() 更新。
  int16_t r = WiFi.scanNetworks(/*async=*/true, /*hidden=*/true);
  if (r == WIFI_SCAN_RUNNING) {
    scan_in_progress = true;
    Serial.println("WiFi scan started (async)");
  } else if (r >= 0) {
    scan_count = r;
    scan_in_progress = false;
    Serial.printf("WiFi scan found %d\n", scan_count);
  } else {
    scan_count = 0;
    scan_in_progress = false;
    Serial.println("WiFi scan failed to start");
  }
}

void pollScan() {
  if (!scan_in_progress) {
    return;
  }
  int16_t n = WiFi.scanComplete();
  if (n == WIFI_SCAN_RUNNING) {
    return;
  }
  scan_in_progress = false;
  scan_count = (n < 0) ? 0 : n;
  Serial.printf("WiFi scan found %d\n", scan_count);
  if (ui_state == ST_WIFI_LIST) {
    needs_full_redraw = true;
    redraw();
  }
}

void drawHeader(const char *title) {
  lcd.fillRect(0, 0, kScreenW, 32, TFT_NAVY);
  lcd.setFont(&fonts::efontTW_16);
  lcd.setTextDatum(middle_left);
  lcd.setTextColor(TFT_WHITE, TFT_NAVY);
  lcd.drawString(title, 8, 16);
}

void drawButton(const Button &b, uint16_t fill, uint16_t text_color = TFT_WHITE) {
  lcd.fillRoundRect(b.x, b.y, b.w, b.h, 8, fill);
  lcd.setFont(&fonts::efontTW_16);
  lcd.setTextDatum(middle_center);
  lcd.setTextColor(text_color, fill);
  lcd.drawString(b.label, b.x + b.w / 2, b.y + b.h / 2);
}

void flashButton(const Button &b) {
  drawButton(b, TFT_WHITE, TFT_BLACK);
}

Button btn_touch_test{168, 186, 140, 40, "觸控測試"};
Button btn_touch_back{232, 2, 80, 28, "返回"};
Button btn_touch_header{232, 2, 80, 28, "觸控"};
Button btn_change_wifi{12, 186, 140, 40, "改 WiFi"};
Button btn_rescan{12, 186, 140, 40, "重新掃描"};
Button btn_cancel{168, 186, 140, 40, "取消"};
Button btn_connect{168, 186, 140, 40, "連接"};
Button btn_back{12, 186, 140, 40, "返回"};
Button btn_keyboard{12, 186, 140, 40, "螢幕鍵盤"};
Button btn_phone_input{12, 186, 70, 40, "手機"};
Button btn_up{272, 40, 40, 70, "^"};
Button btn_down{272, 116, 40, 70, "v"};

void drawBootOrConnecting() {
  if (needs_full_redraw || last_drawn != ui_state) {
    lcd.fillScreen(TFT_BLACK);
    drawHeader("NiceMCU-32S");
    lcd.setFont(&fonts::efontTW_16);
    lcd.setTextDatum(middle_center);
    lcd.setTextColor(TFT_CYAN, TFT_BLACK);
    if (ui_state == ST_BOOT) {
      lcd.drawString("正在啟動…", 160, 110);
    } else if (saved_ssid.length()) {
      lcd.drawString("正在連線", 160, 96);
      lcd.setTextColor(TFT_YELLOW, TFT_BLACK);
      lcd.drawString(saved_ssid, 160, 128);
    } else {
      lcd.drawString("正在連線…", 160, 110);
    }
    last_drawn = ui_state;
    needs_full_redraw = false;
  }
}

void drawClock() {
  struct tm timeinfo = {};
  bool has_time = getLocalTime(&timeinfo, 10);
  if (has_time) {
    ntp_ready = true;
  }

  if (needs_full_redraw || last_drawn != ST_CLOCK) {
    lcd.fillScreen(TFT_BLACK);
    last_drawn = ST_CLOCK;
    needs_full_redraw = false;
  }

  drawHeader(wifi_connected ? WiFi.SSID().c_str() : "未連線");

  lcd.setTextDatum(middle_center);
  if (has_time) {
    char timeStr[16];
    char dateStr[24];
    strftime(timeStr, sizeof(timeStr), "%H:%M:%S", &timeinfo);
    strftime(dateStr, sizeof(dateStr), "%Y-%m-%d", &timeinfo);

    lcd.setFont(&fonts::Font4);
    lcd.setTextSize(2);
    lcd.setTextColor(TFT_YELLOW, TFT_BLACK);
    lcd.drawString(timeStr, 160, 92);

    lcd.setTextSize(1);
    lcd.setFont(&fonts::efontTW_16);
    lcd.setTextColor(TFT_LIGHTGREY, TFT_BLACK);
    lcd.drawString(dateStr, 160, 138);
    lcd.setTextColor(TFT_DARKGREY, TFT_BLACK);
    lcd.drawString("香港時間  UTC+8", 160, 162);
  } else {
    lcd.setFont(&fonts::efontTW_16);
    lcd.setTextColor(TFT_YELLOW, TFT_BLACK);
    lcd.drawString("正在對時…", 160, 110);
  }

  if (wifi_connected) {
    lcd.setFont(&fonts::efontTW_16);
    lcd.setTextColor(TFT_GREEN, TFT_BLACK);
    lcd.setTextDatum(middle_center);
    String ipLine = "IP  " + WiFi.localIP().toString();
    lcd.drawString(ipLine, 160, 172);
  }

  drawButton(btn_change_wifi, TFT_DARKCYAN);
  drawButton(btn_touch_test, TFT_NAVY);
}

void drawWifiList() {
  lcd.fillScreen(TFT_BLACK);
  drawHeader("選擇 WiFi");
  drawButton(btn_touch_header, TFT_MAROON);
  last_drawn = ST_WIFI_LIST;
  needs_full_redraw = false;

  lcd.setFont(&fonts::efontTW_16);
  if (scan_in_progress) {
    lcd.setTextDatum(middle_center);
    lcd.setTextColor(TFT_CYAN, TFT_BLACK);
    lcd.drawString("正在掃描 WiFi…", 160, 110);
    lcd.setTextColor(TFT_LIGHTGREY, TFT_BLACK);
    lcd.drawString("請稍等，唔使再撳", 160, 138);
  } else if (scan_count <= 0) {
    lcd.setTextDatum(middle_center);
    lcd.setTextColor(TFT_ORANGE, TFT_BLACK);
    lcd.drawString("搵唔到網絡，試下重新掃描", 160, 110);
  } else {
    const int row_h = 28;
    const int top = 40;
    for (int i = 0; i < kVisibleRows; ++i) {
      int idx = list_offset + i;
      if (idx >= scan_count) {
        break;
      }
      int y = top + i * row_h;
      bool sel = (idx == list_selected);
      uint16_t bg = sel ? TFT_DARKCYAN : TFT_BLACK;
      lcd.fillRect(8, y, 256, row_h - 2, bg);
      lcd.setTextDatum(middle_left);
      lcd.setTextColor(TFT_WHITE, bg);
      String name = WiFi.SSID(idx);
      if (!name.length()) {
        name = "(隱藏網絡)";
      }
      if (name.length() > 16) {
        name = name.substring(0, 16) + "...";
      }
      lcd.drawString(name, 14, y + (row_h - 2) / 2);
      lcd.setTextDatum(middle_right);
      lcd.setTextColor(TFT_LIGHTGREY, bg);
      lcd.drawString(String(WiFi.RSSI(idx)) + " dBm", 258, y + (row_h - 2) / 2);
    }
    drawButton(btn_up, TFT_NAVY);
    drawButton(btn_down, TFT_NAVY);
  }
  drawButton(btn_rescan, TFT_DARKCYAN);
  drawButton(btn_cancel, TFT_DARKGREY);
}

String htmlEscape(const String &s) {
  String o;
  o.reserve(s.length());
  for (unsigned i = 0; i < s.length(); ++i) {
    char c = s[i];
    if (c == '&') {
      o += "&amp;";
    } else if (c == '<') {
      o += "&lt;";
    } else if (c == '>') {
      o += "&gt;";
    } else if (c == '"') {
      o += "&quot;";
    } else {
      o += c;
    }
  }
  return o;
}

void handlePortalRoot() {
  String html =
      F("<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>連 WiFi</title>"
        "<style>"
        "body{font-family:sans-serif;background:#111;color:#fff;margin:24px}"
        "h2{font-size:22px;font-weight:600}"
        "p{color:#bbb;line-height:1.4}"
        "input,button{width:100%;font-size:22px;padding:14px;margin:12px 0;"
        "border-radius:10px;border:0;box-sizing:border-box}"
        "button{background:#1a6;color:#fff}"
        "</style></head><body>"
        "<h2>連到 {{SSID}}</h2>"
        "<form method='POST' action='/save'>"
        "<input type='password' name='pass' placeholder='WiFi 密碼' autofocus>"
        "<button type='submit'>連接</button>"
        "</form>"
        "<p>密碼可以留空。提交之後，板子會自己去連呢個網絡。</p>"
        "</body></html>");
  html.replace("{{SSID}}", htmlEscape(pending_ssid));
  web.sendHeader("Connection", "close");
  web.send(200, "text/html; charset=utf-8", html);
}

void handlePortalSave() {
  password_buf = web.hasArg("pass") ? web.arg("pass") : "";
  web.send(200, "text/html; charset=utf-8",
           F("<!doctype html><html><head><meta charset='utf-8'>"
             "<meta name='viewport' content='width=device-width,initial-scale=1'>"
             "<title>已收到</title>"
             "<style>body{font-family:sans-serif;background:#111;color:#fff;margin:24px}</style>"
             "</head><body><h2>已收到密碼</h2>"
             "<p>板子而家連緊 WiFi，可以返去睇螢幕。</p></body></html>"));
  portal_got_password = true;
}

void handlePortalFavicon() {
  web.send(204, "text/plain", "");
}

void handlePortalRedirect() {
  web.sendHeader("Cache-Control", "no-cache");
  web.sendHeader("Connection", "close");
  web.sendHeader("Location", "http://192.168.4.1/");
  web.send(302, "text/plain", "");
}

void stopConfigPortal() {
  if (!portal_active) {
    return;
  }
  web.stop();
  dns.stop();
  WiFi.softAPdisconnect(true);
  portal_active = false;
  portal_got_password = false;
  last_ap_clients = -1;
}

void startConfigPortal() {
  if (portal_active) {
    return;
  }
  // 只用 AP，唔好 AP+STA：掃描完之後一齊開會令熱點好唔穩，手機連到但開唔到網頁
  WiFi.persistent(false);
  WiFi.disconnect(false, false);
  WiFi.mode(WIFI_AP);
  WiFi.setSleep(false);
  delay(30);
  IPAddress apIP(192, 168, 4, 1);
  IPAddress netmask(255, 255, 255, 0);
  WiFi.softAPConfig(apIP, apIP, netmask);
  bool ok = WiFi.softAP(kApName, nullptr, 1, 0, 4);
  delay(120);
  if (!ok || WiFi.softAPIP() != apIP) {
    Serial.println("softAP start retry");
    WiFi.softAPConfig(apIP, apIP, netmask);
    ok = WiFi.softAP(kApName, nullptr, 1, 0, 4);
    delay(200);
  }
  dns.setErrorReplyCode(DNSReplyCode::NoError);
  dns.start(53, "*", apIP);
  web.on("/", HTTP_GET, handlePortalRoot);
  web.on("/save", HTTP_POST, handlePortalSave);
  web.on("/save", HTTP_GET, handlePortalSave);
  web.on("/generate_204", handlePortalRedirect);
  web.on("/gen_204", handlePortalRedirect);
  web.on("/hotspot-detect.html", handlePortalRoot);
  web.on("/canonical.html", handlePortalRoot);
  web.on("/favicon.ico", handlePortalFavicon);
  web.onNotFound(handlePortalRedirect);
  web.begin();
  portal_active = true;
  portal_got_password = false;
  last_ap_clients = -1;
  Serial.printf("Config portal %s  %s  ok=%d\n", kApName, WiFi.softAPIP().toString().c_str(), ok);
}

void applyPasswordAndConnect() {
  if (!pending_ssid.length()) {
    return;
  }
  saveWifi(pending_ssid, password_buf);
  beginConnect(pending_ssid, password_buf);
  redraw();
}

// 3×4 多擊 T9 鍵盤（唔係預測詞庫 T9），掣夠大方便手指撳
constexpr int kKeyCols = 3;
constexpr int kKeyRows = 4;
constexpr int kKeyCount = 12;
constexpr int kKeyW = 97;
constexpr int kKeyH = 36;
constexpr int kKeyGapX = 6;
constexpr int kKeyGapY = 3;
constexpr int kKeyOx = 8;
constexpr int kKeyOy = 46;
constexpr int kPwdY = 22;
constexpr int kPwdH = 22;
constexpr int kFnY = 206;
constexpr int kFnH = 30;
constexpr int kFnW = 72;
constexpr int kFnGap = 6;
constexpr int kFnOx = 8;

const char *kT9Lower[] = {".,?!", "abc", "def", "ghi", "jkl", "mno", "pqrs", "tuv", "wxyz"};
const char *kT9Upper[] = {".,?!", "ABC", "DEF", "GHI", "JKL", "MNO", "PQRS", "TUV", "WXYZ"};

// WiFi 密碼常用符號；最後一格係「返回」
const char kSymSet[] = ".,?!-@_#*/+=$%&():;'\"~\\^[]<>";
constexpr int kSymCount = (int)(sizeof(kSymSet) - 1);
constexpr int kSymCols = 6;
constexpr int kSymRows = 5;
constexpr int kSymW = 48;
constexpr int kSymH = 26;
constexpr int kSymGapX = 3;
constexpr int kSymGapY = 3;
constexpr int kSymOx = 8;
constexpr int kSymOy = 46;

void resetT9() {
  t9_has_pending = false;
  t9_pending_key = -1;
  t9_pending_idx = 0;
  t9_pending_char = 0;
  t9_pending_ms = 0;
  t9_symbol_picker = false;
  t9_held_key = -1;
  t9_key_down_ms = 0;
  t9_long_fired = false;
  kb_mode = KB_ABC_LOWER;
}

int t9DigitOf(int index) {
  if (index >= 0 && index <= 8) {
    return index + 1;
  }
  if (index == 10) {
    return 0;
  }
  return -1;
}

const char *t9LettersOf(int index) {
  if (index < 0 || index > 8) {
    return "";
  }
  return (kb_mode == KB_ABC_UPPER) ? kT9Upper[index] : kT9Lower[index];
}

const char *modeLabel() {
  if (kb_mode == KB_ABC_UPPER) {
    return "ABC";
  }
  if (kb_mode == KB_DIGITS) {
    return "123";
  }
  return "abc";
}

uint16_t modeColor() {
  if (kb_mode == KB_ABC_UPPER) {
    return TFT_ORANGE;
  }
  if (kb_mode == KB_DIGITS) {
    return TFT_DARKGREEN;
  }
  return TFT_NAVY;
}

void keyRect(int index, int &x, int &y) {
  x = kKeyOx + (index % kKeyCols) * (kKeyW + kKeyGapX);
  y = kKeyOy + (index / kKeyCols) * (kKeyH + kKeyGapY);
}

void drawOneKey(int index, bool pressed) {
  int x, y;
  keyRect(index, x, y);
  uint16_t bg = pressed ? TFT_WHITE : TFT_DARKGREY;
  uint16_t fg = pressed ? TFT_BLACK : TFT_WHITE;
  uint16_t sub = pressed ? TFT_BLACK : TFT_CYAN;
  lcd.fillRoundRect(x, y, kKeyW, kKeyH, 6, bg);

  const char *digit = "";
  const char *letters = "";
  switch (index) {
    case 0: digit = "1"; letters = ".,?!"; break;
    case 1: digit = "2"; letters = "ABC"; break;
    case 2: digit = "3"; letters = "DEF"; break;
    case 3: digit = "4"; letters = "GHI"; break;
    case 4: digit = "5"; letters = "JKL"; break;
    case 5: digit = "6"; letters = "MNO"; break;
    case 6: digit = "7"; letters = "PQRS"; break;
    case 7: digit = "8"; letters = "TUV"; break;
    case 8: digit = "9"; letters = "WXYZ"; break;
    case 9: digit = "*"; letters = "符號"; break;
    case 10: digit = "0"; letters = "空白"; break;
    case 11: digit = "#"; letters = "模式"; break;
    default: break;
  }

  lcd.setFont(&fonts::Font2);
  lcd.setTextDatum(middle_center);
  lcd.setTextColor(fg, bg);
  lcd.drawString(digit, x + kKeyW / 2, y + 13);
  lcd.setFont(&fonts::efontTW_10);
  lcd.setTextColor(sub, bg);
  lcd.drawString(letters, x + kKeyW / 2, y + 28);
}

void drawKeyboardKeys() {
  for (int i = 0; i < kKeyCount; ++i) {
    drawOneKey(i, false);
  }
}

void symRect(int index, int &x, int &y) {
  x = kSymOx + (index % kSymCols) * (kSymW + kSymGapX);
  y = kSymOy + (index / kSymCols) * (kSymH + kSymGapY);
}

void drawOneSymbol(int index, bool pressed) {
  int x, y;
  symRect(index, x, y);
  uint16_t bg = pressed ? TFT_WHITE : TFT_DARKGREY;
  uint16_t fg = pressed ? TFT_BLACK : TFT_WHITE;
  lcd.fillRoundRect(x, y, kSymW, kSymH, 4, bg);
  lcd.setTextDatum(middle_center);
  lcd.setTextColor(fg, bg);
  if (index == kSymCount) {
    lcd.setFont(&fonts::efontTW_10);
    lcd.drawString("返回", x + kSymW / 2, y + kSymH / 2);
  } else if (index < kSymCount) {
    char s[3] = {kSymSet[index], 0, 0};
    lcd.setFont(&fonts::Font2);
    lcd.drawString(s, x + kSymW / 2, y + kSymH / 2);
  }
}

void drawSymbolPicker() {
  lcd.fillRect(0, kKeyOy - 1, kScreenW, kFnY - (kKeyOy - 1), TFT_BLACK);
  for (int i = 0; i <= kSymCount; ++i) {
    drawOneSymbol(i, false);
  }
}

void drawPasswordField() {
  lcd.fillRoundRect(8, kPwdY, 226, kPwdH, 5, TFT_NAVY);
  uint16_t mbg = modeColor();
  lcd.fillRoundRect(238, kPwdY, 74, kPwdH, 5, mbg);
  lcd.setFont(&fonts::efontTW_16);
  lcd.setTextDatum(middle_center);
  lcd.setTextColor(TFT_WHITE, mbg);
  lcd.drawString(modeLabel(), 275, kPwdY + kPwdH / 2);

  lcd.setTextDatum(middle_left);
  if (password_buf.isEmpty()) {
    lcd.setTextColor(TFT_LIGHTGREY, TFT_NAVY);
    lcd.drawString("（空白就直接連接）", 16, kPwdY + kPwdH / 2);
    return;
  }

  // 已確定嘅字用 ●，正在多擊選擇嘅字用黃色顯示，方便睇而家揀到邊個
  int cx = 16;
  const int max_show = 18;
  int n = (int)password_buf.length();
  int start_i = (n > max_show) ? (n - max_show) : 0;
  for (int i = start_i; i < n; ++i) {
    bool pending = t9_has_pending && (i == n - 1);
    String bit;
    if (pending) {
      bit = (password_buf[i] == ' ') ? String("_") : String(password_buf[i]);
      lcd.setTextColor(TFT_YELLOW, TFT_NAVY);
    } else {
      bit = "●";
      lcd.setTextColor(TFT_WHITE, TFT_NAVY);
    }
    lcd.drawString(bit, cx, kPwdY + kPwdH / 2);
    cx += lcd.textWidth(bit) + 1;
  }
}

struct FuncKey {
  int x, y, w, h;
  const char *label;
  uint16_t bg;
  int id;
};

void getFuncKeys(FuncKey *items) {
  items[0] = {kFnOx, kFnY, kFnW, kFnH, "刪除", TFT_MAROON, 100};
  items[1] = {kFnOx + (kFnW + kFnGap), kFnY, kFnW, kFnH, "連接", TFT_DARKCYAN, 101};
  items[2] = {kFnOx + 2 * (kFnW + kFnGap), kFnY, kFnW, kFnH, "手機", TFT_NAVY, 102};
  items[3] = {kFnOx + 3 * (kFnW + kFnGap), kFnY, kFnW, kFnH, "取消", TFT_DARKGREY, 103};
}

int hitFuncKey(int x, int y) {
  FuncKey items[4];
  getFuncKeys(items);
  for (int i = 0; i < 4; ++i) {
    const FuncKey &it = items[i];
    const int pad = 6;
    if (x >= it.x - pad && x < it.x + it.w + pad && y >= it.y - pad && y < it.y + it.h + pad) {
      return it.id;
    }
  }
  return -1;
}

void drawPasswordFuncKeys(int lit = -1) {
  lcd.setFont(&fonts::efontTW_16);
  lcd.setTextDatum(middle_center);
  FuncKey items[4];
  getFuncKeys(items);
  for (auto &it : items) {
    uint16_t bg = (lit == it.id) ? TFT_WHITE : it.bg;
    uint16_t fg = (lit == it.id) ? TFT_BLACK : TFT_WHITE;
    lcd.fillRoundRect(it.x, it.y, it.w, it.h, 6, bg);
    lcd.setTextColor(fg, bg);
    lcd.drawString(it.label, it.x + it.w / 2, it.y + it.h / 2);
  }
}

void clearKeyHighlight() {
  if (pressed_ctl < 0 || !use_keyboard) {
    return;
  }
  if (t9_symbol_picker && pressed_ctl >= 200) {
    drawOneSymbol(pressed_ctl - 200, false);
  } else if (!t9_symbol_picker && pressed_ctl < kKeyCount) {
    drawOneKey(pressed_ctl, false);
  } else if (pressed_ctl >= 100 && pressed_ctl < 200) {
    drawPasswordFuncKeys(-1);
  }
  pressed_ctl = -1;
}

void commitT9Pending() {
  if (!t9_has_pending) {
    return;
  }
  t9_has_pending = false;
  t9_pending_key = -1;
  t9_pending_idx = 0;
  t9_pending_char = 0;
  if (ui_state == ST_WIFI_PASSWORD && use_keyboard) {
    drawPasswordField();
  }
}

void t9ApplyLongPress(int index) {
  if (t9_long_fired) {
    return;
  }
  int digit = t9DigitOf(index);
  if (digit < 0 || kb_mode == KB_DIGITS) {
    return;
  }
  char ch = static_cast<char>('0' + digit);
  if (t9_has_pending && t9_pending_key == index && password_buf.length()) {
    password_buf.setCharAt(password_buf.length() - 1, ch);
  } else if (password_buf.length() < 63) {
    password_buf += ch;
  }
  t9_has_pending = false;
  t9_pending_key = -1;
  t9_pending_idx = 0;
  t9_pending_char = 0;
  t9_long_fired = true;
  drawPasswordField();
}

void pollT9() {
  if (ui_state != ST_WIFI_PASSWORD || !use_keyboard) {
    return;
  }
  if (t9_has_pending && !t9_long_fired) {
    bool holding_same = touch_held && t9_held_key == t9_pending_key;
    if (!holding_same && millis() - t9_pending_ms >= kT9CommitMs) {
      commitT9Pending();
    }
  }
  if (touch_held && !t9_long_fired && !t9_symbol_picker && t9_held_key >= 0 &&
      t9_held_key < kKeyCount && t9_held_key != 9 && t9_held_key != 11 &&
      kb_mode != KB_DIGITS && millis() - t9_key_down_ms >= kT9LongPressMs) {
    t9ApplyLongPress(t9_held_key);
  }
}

void t9TapKey(int index) {
  if (index == 11) {  // # 檢點模式
    commitT9Pending();
    if (kb_mode == KB_ABC_LOWER) {
      kb_mode = KB_ABC_UPPER;
    } else if (kb_mode == KB_ABC_UPPER) {
      kb_mode = KB_DIGITS;
    } else {
      kb_mode = KB_ABC_LOWER;
    }
    drawPasswordField();
    return;
  }
  if (index == 9) {  // * 符號
    commitT9Pending();
    t9_symbol_picker = true;
    pressed_ctl = -1;
    drawSymbolPicker();
    return;
  }

  int digit = t9DigitOf(index);
  if (kb_mode == KB_DIGITS) {
    commitT9Pending();
    if (digit >= 0 && password_buf.length() < 63) {
      password_buf += static_cast<char>('0' + digit);
    }
    drawPasswordField();
    return;
  }

  if (index == 10) {  // 0：空白（長按先入 0）
    commitT9Pending();
    if (password_buf.length() < 63) {
      password_buf += ' ';
      t9_has_pending = true;
      t9_pending_key = 10;
      t9_pending_idx = 0;
      t9_pending_char = ' ';
      t9_pending_ms = millis();
    }
    drawPasswordField();
    return;
  }

  const char *letters = t9LettersOf(index);
  int nlet = letters ? (int)strlen(letters) : 0;
  if (nlet <= 0) {
    return;
  }
  if (t9_has_pending && t9_pending_key == index) {
    t9_pending_idx = (t9_pending_idx + 1) % nlet;
    t9_pending_char = letters[t9_pending_idx];
    if (password_buf.length()) {
      password_buf.setCharAt(password_buf.length() - 1, t9_pending_char);
    }
  } else {
    commitT9Pending();
    if (password_buf.length() < 63) {
      t9_pending_idx = 0;
      t9_pending_char = letters[0];
      password_buf += t9_pending_char;
      t9_has_pending = true;
      t9_pending_key = index;
    }
  }
  t9_pending_ms = millis();
  drawPasswordField();
}

void drawKeyboardHeader() {
  lcd.fillRect(0, 0, kScreenW, kPwdY, TFT_NAVY);
  lcd.setFont(&fonts::efontTW_16);
  lcd.setTextDatum(middle_left);
  lcd.setTextColor(TFT_WHITE, TFT_NAVY);
  String title = pending_ssid;
  if (title.length() > 18) {
    title = title.substring(0, 18) + "...";
  }
  lcd.drawString(title, 8, kPwdY / 2);
}

void drawPortalScreen() {
  lcd.fillScreen(TFT_BLACK);
  drawHeader("輸入密碼");
  last_drawn = ST_WIFI_PASSWORD;
  needs_full_redraw = false;
  pressed_ctl = -1;

  lcd.setFont(&fonts::efontTW_16);
  lcd.setTextDatum(middle_center);
  lcd.setTextColor(TFT_YELLOW, TFT_BLACK);
  lcd.drawString(pending_ssid, 160, 44);

  lcd.setTextColor(TFT_WHITE, TFT_BLACK);
  lcd.drawString("用手機連呢個 WiFi：", 160, 72);
  lcd.setFont(&fonts::Font4);
  lcd.setTextColor(TFT_CYAN, TFT_BLACK);
  lcd.drawString(kApName, 160, 102);

  lcd.setFont(&fonts::efontTW_16);
  lcd.setTextColor(TFT_LIGHTGREY, TFT_BLACK);
  lcd.drawString("瀏覽器會自己打開；冇就去", 160, 130);
  lcd.setTextColor(TFT_CYAN, TFT_BLACK);
  lcd.drawString("192.168.4.1", 160, 150);

  int n = portal_active ? WiFi.softAPgetStationNum() : 0;
  last_ap_clients = n;
  lcd.setTextColor(n > 0 ? TFT_GREEN : TFT_ORANGE, TFT_BLACK);
  lcd.drawString(n > 0 ? "手機已連上，請輸入密碼" : "等待手機連接…", 160, 170);

  drawButton(btn_keyboard, TFT_DARKCYAN);
  drawButton(btn_cancel, TFT_DARKGREY);
}

void drawPassword() {
  if (!use_keyboard) {
    drawPortalScreen();
    return;
  }
  lcd.fillScreen(TFT_BLACK);
  drawKeyboardHeader();
  last_drawn = ST_WIFI_PASSWORD;
  needs_full_redraw = false;
  pressed_ctl = -1;
  drawPasswordField();
  if (t9_symbol_picker) {
    drawSymbolPicker();
  } else {
    drawKeyboardKeys();
  }
  drawPasswordFuncKeys();
}

void kickTouchAutoSleep() {
  // 唔好再 Wire.begin，以免打亂 LovyanGFX 已經開咗嘅 I2C
  Wire.beginTransmission(kTouchAddress);
  Wire.write(0xFE);
  Wire.write(0x01);
  Wire.endTransmission();
}

void disableTouchAutoSleep() {
  // CST816D 預設會自動瞓，第一下觸控好容易滯或者被吞
  Wire.begin(kTouchSda, kTouchScl, 400000);
  Wire.setTimeOut(50);  // 避免 I2C NACK 時卡住數秒
  for (int i = 0; i < 3; ++i) {
    Wire.beginTransmission(kTouchAddress);
    Wire.write(0xFE);
    Wire.write(0x01);
    if (Wire.endTransmission() == 0) {
      last_sleep_kick = millis();
      return;
    }
    delay(20);
  }
}

void drawFailed() {
  lcd.fillScreen(TFT_BLACK);
  drawHeader("連線失敗");
  drawButton(btn_touch_header, TFT_MAROON);
  last_drawn = ST_FAILED;
  needs_full_redraw = false;

  lcd.setFont(&fonts::efontTW_16);
  lcd.setTextDatum(middle_center);
  lcd.setTextColor(TFT_RED, TFT_BLACK);
  lcd.drawString("連唔上呢個網絡", 160, 90);
  lcd.setTextColor(TFT_YELLOW, TFT_BLACK);
  lcd.drawString(pending_ssid.length() ? pending_ssid : saved_ssid, 160, 122);
  lcd.setTextColor(TFT_WHITE, TFT_BLACK);
  lcd.drawString("檢查密碼或者改連第二個", 160, 154);
  drawButton(btn_rescan, TFT_DARKCYAN);
  drawButton(btn_cancel, TFT_DARKGREY);
}


void resetTouchTest() {
  ttest_min_mx = 9999;
  ttest_max_mx = -1;
  ttest_min_my = 9999;
  ttest_max_my = -1;
  ttest_min_rx = 9999;
  ttest_max_rx = -1;
  ttest_min_ry = 9999;
  ttest_max_ry = -1;
  ttest_prev_x = -1;
  ttest_prev_y = -1;
  ttest_last_mx = -1;
  ttest_last_my = -1;
  ttest_last_rx = -1;
  ttest_last_ry = -1;
  ttest_down = false;
}

void enterTouchTest() {
  ttest_back = ui_state;
  resetTouchTest();
  ui_state = ST_TOUCH_TEST;
  needs_full_redraw = true;
}

void drawEdgeGuides() {
  lcd.setColor(TFT_DARKGREY);
  // 四角同四邊中點標記，方便對住掃
  int marks[8][2] = {
      {0, 0}, {kScreenW - 1, 0}, {0, kScreenH - 1}, {kScreenW - 1, kScreenH - 1},
      {kScreenW / 2, 0}, {kScreenW / 2, kScreenH - 1}, {0, kScreenH / 2}, {kScreenW - 1, kScreenH / 2}};
  for (auto &m : marks) {
    int x = m[0];
    int y = m[1];
    int dx = (x < kScreenW / 2) ? 18 : -18;
    int dy = (y < kScreenH / 2) ? 18 : -18;
    lcd.drawLine(x, y, x + dx, y, TFT_YELLOW);
    lcd.drawLine(x, y, x, y + dy, TFT_YELLOW);
  }
  lcd.drawRect(0, 0, kScreenW, kScreenH, TFT_DARKGREY);
}

void drawTouchTestInfo() {
  lcd.fillRect(36, 40, 248, 148, TFT_BLACK);
  lcd.setFont(&fonts::efontTW_16);
  lcd.setTextDatum(middle_center);
  lcd.setTextColor(TFT_LIGHTGREY, TFT_BLACK);
  lcd.drawString("用手指沿四邊掃一圈", 160, 52);
  lcd.setTextColor(TFT_WHITE, TFT_BLACK);
  char buf[48];
  if (ttest_down) {
    snprintf(buf, sizeof(buf), "畫面  X %d  Y %d", ttest_last_mx, ttest_last_my);
    lcd.drawString(buf, 160, 80);
    snprintf(buf, sizeof(buf), "原始  X %d  Y %d", ttest_last_rx, ttest_last_ry);
    lcd.drawString(buf, 160, 104);
  } else {
    lcd.drawString("畫面  X --  Y --", 160, 80);
    lcd.drawString("原始  X --  Y --", 160, 104);
  }
  if (ttest_max_mx >= 0) {
    lcd.setTextColor(TFT_CYAN, TFT_BLACK);
    snprintf(buf, sizeof(buf), "畫面範圍  X %d–%d  Y %d–%d", ttest_min_mx, ttest_max_mx,
             ttest_min_my, ttest_max_my);
    lcd.drawString(buf, 160, 132);
    snprintf(buf, sizeof(buf), "原始範圍  X %d–%d  Y %d–%d", ttest_min_rx, ttest_max_rx,
             ttest_min_ry, ttest_max_ry);
    lcd.drawString(buf, 160, 156);
    int x_gap = (ttest_min_mx > 8 ? ttest_min_mx : 0) +
                ((kScreenW - 1 - ttest_max_mx) > 8 ? (kScreenW - 1 - ttest_max_mx) : 0);
    int y_gap = (ttest_min_my > 8 ? ttest_min_my : 0) +
                ((kScreenH - 1 - ttest_max_my) > 8 ? (kScreenH - 1 - ttest_max_my) : 0);
    lcd.setTextColor((x_gap || y_gap) ? TFT_ORANGE : TFT_GREEN, TFT_BLACK);
    if (x_gap || y_gap) {
      lcd.drawString("側邊可能掃唔到最盡", 160, 176);
    } else {
      lcd.drawString("四邊都掃到最盡", 160, 176);
    }
  } else {
    lcd.setTextColor(TFT_DARKGREY, TFT_BLACK);
    lcd.drawString("全屏應該係 320×240", 160, 144);
  }
}

void drawTouchCrosshair(int x, int y, uint16_t color) {
  if (x < 0 || y < 0) {
    return;
  }
  lcd.drawFastHLine(0, y, kScreenW, color);
  lcd.drawFastVLine(x, 0, kScreenH, color);
  lcd.fillCircle(x, y, 4, color);
}

void drawTouchTest() {
  lcd.fillScreen(TFT_BLACK);
  drawHeader("觸控測試");
  drawButton(btn_touch_back, TFT_MAROON);
  drawEdgeGuides();
  drawTouchTestInfo();
  last_drawn = ST_TOUCH_TEST;
  needs_full_redraw = false;
  ttest_prev_x = -1;
  ttest_prev_y = -1;
}

void updateTouchTest() {
  lgfx::touch_point_t tp = {};
  uint8_t n = lcd.getTouchRaw(&tp);
  bool down = n > 0;
  int rx = tp.x;
  int ry = tp.y;
  int mx = -1;
  int my = -1;
  if (down) {
    lgfx::touch_point_t mapped = tp;
    lcd.convertRawXY(&mapped);
    mx = mapped.x;
    my = mapped.y;
    if (mx < ttest_min_mx) ttest_min_mx = mx;
    if (mx > ttest_max_mx) ttest_max_mx = mx;
    if (my < ttest_min_my) ttest_min_my = my;
    if (my > ttest_max_my) ttest_max_my = my;
    if (rx < ttest_min_rx) ttest_min_rx = rx;
    if (rx > ttest_max_rx) ttest_max_rx = rx;
    if (ry < ttest_min_ry) ttest_min_ry = ry;
    if (ry > ttest_max_ry) ttest_max_ry = ry;
    if (mx != ttest_last_mx || my != ttest_last_my || !ttest_down) {
      Serial.printf("touch map=%d,%d raw=%d,%d range map X %d..%d Y %d..%d raw X %d..%d Y %d..%d\n",
                    mx, my, rx, ry, ttest_min_mx, ttest_max_mx, ttest_min_my, ttest_max_my,
                    ttest_min_rx, ttest_max_rx, ttest_min_ry, ttest_max_ry);
    }
  }

  bool changed = (down != ttest_down) || (down && (mx != ttest_last_mx || my != ttest_last_my));
  ttest_down = down;
  ttest_last_mx = mx;
  ttest_last_my = my;
  ttest_last_rx = rx;
  ttest_last_ry = ry;
  if (!changed && ttest_prev_x == mx && ttest_prev_y == my) {
    return;
  }

  // 擦走舊十字，再畫標記同新位置，避免成屏閃
  if (ttest_prev_x >= 0) {
    drawTouchCrosshair(ttest_prev_x, ttest_prev_y, TFT_BLACK);
  }
  drawEdgeGuides();
  drawHeader("觸控測試");
  drawButton(btn_touch_back, TFT_MAROON);
  drawTouchTestInfo();
  if (down) {
    drawTouchCrosshair(mx, my, TFT_CYAN);
    ttest_prev_x = mx;
    ttest_prev_y = my;
  } else {
    ttest_prev_x = -1;
    ttest_prev_y = -1;
  }
}

void handleTouchTestTouch(int x, int y) {
  if (hit(btn_touch_back, x, y)) {
    flashButton(btn_touch_back);
    ui_state = ttest_back;
    needs_full_redraw = true;
    redraw();
  }
}

void redraw() {
  switch (ui_state) {
    case ST_BOOT:
    case ST_CONNECTING:
      drawBootOrConnecting();
      break;
    case ST_CLOCK:
      drawClock();
      break;
    case ST_WIFI_LIST:
      drawWifiList();
      break;
    case ST_WIFI_PASSWORD:
      drawPassword();
      break;
    case ST_FAILED:
      drawFailed();
      break;
    case ST_TOUCH_TEST:
      drawTouchTest();
      break;
  }
}

void handleWifiListTouch(int x, int y) {
  if (hit(btn_touch_header, x, y)) {
    flashButton(btn_touch_header);
    cancelScan();
    enterTouchTest();
    redraw();
    return;
  }
  if (hit(btn_rescan, x, y)) {
    flashButton(btn_rescan);
    startScan();
    redraw();
    return;
  }
  if (hit(btn_cancel, x, y)) {
    flashButton(btn_cancel);
    cancelScan();
    if (wifi_connected) {
      ui_state = ST_CLOCK;
      needs_full_redraw = true;
      redraw();
    } else if (saved_ssid.length()) {
      beginConnect(saved_ssid, saved_pass);
      redraw();
    }
    return;
  }
  if (scan_count > 0 && hit(btn_up, x, y)) {
    flashButton(btn_up);
    if (list_offset > 0) {
      list_offset--;
    }
    needs_full_redraw = true;
    redraw();
    return;
  }
  if (scan_count > 0 && hit(btn_down, x, y)) {
    flashButton(btn_down);
    if (list_offset + kVisibleRows < scan_count) {
      list_offset++;
    }
    needs_full_redraw = true;
    redraw();
    return;
  }
  if (!scan_in_progress && x >= 8 && x < 278 && y >= 40 && y < 40 + kVisibleRows * 28) {
    int row = (y - 40) / 28;
    int idx = list_offset + row;
    if (idx >= 0 && idx < scan_count) {
      list_selected = idx;
      pending_ssid = WiFi.SSID(idx);
      password_buf = "";
      resetT9();
      use_keyboard = false;
      cancelScan();
      ui_state = ST_WIFI_PASSWORD;
      needs_full_redraw = true;
      // 先畫畫面，再開熱點，避免撳完名單要等 AP 先有反應
      redraw();
      startConfigPortal();
      if (ui_state == ST_WIFI_PASSWORD && !use_keyboard) {
        drawPortalScreen();
      }
    }
  }
}

bool hitKeyCell(int x, int y, int &index) {
  if (x < kKeyOx || y < kKeyOy) {
    return false;
  }
  int c = (x - kKeyOx) / (kKeyW + kKeyGapX);
  int r = (y - kKeyOy) / (kKeyH + kKeyGapY);
  if (c < 0 || c >= kKeyCols || r < 0 || r >= kKeyRows) {
    return false;
  }
  // 間隙都算入最近嗰粒掣，手指易啲撳中
  index = r * kKeyCols + c;
  return true;
}

bool hitSymbolCell(int x, int y, int &index) {
  if (x < kSymOx || y < kSymOy) {
    return false;
  }
  int c = (x - kSymOx) / (kSymW + kSymGapX);
  int r = (y - kSymOy) / (kSymH + kSymGapY);
  if (c < 0 || c >= kSymCols || r < 0 || r >= kSymRows) {
    return false;
  }
  int idx = r * kSymCols + c;
  if (idx > kSymCount) {
    return false;
  }
  index = idx;
  return true;
}

void handlePasswordTouch(int x, int y) {
  if (!use_keyboard) {
    if (hit(btn_keyboard, x, y)) {
      flashButton(btn_keyboard);
      use_keyboard = true;
      resetT9();
      needs_full_redraw = true;
      redraw();
      return;
    }
    if (hit(btn_cancel, x, y)) {
      flashButton(btn_cancel);
      startScan();
      redraw();
    }
    return;
  }

  int fid = hitFuncKey(x, y);
  if (fid == 100) {  // 刪除
    if (t9_has_pending && password_buf.length()) {
      password_buf.remove(password_buf.length() - 1);
      t9_has_pending = false;
      t9_pending_key = -1;
      t9_pending_idx = 0;
      t9_pending_char = 0;
    } else if (password_buf.length()) {
      password_buf.remove(password_buf.length() - 1);
    }
    pressed_ctl = 100;
    t9_held_key = -1;
    drawPasswordFuncKeys(100);
    drawPasswordField();
    return;
  }
  if (fid == 101) {  // 連接
    commitT9Pending();
    pressed_ctl = 101;
    drawPasswordFuncKeys(101);
    applyPasswordAndConnect();
    return;
  }
  if (fid == 102) {  // 手機
    commitT9Pending();
    t9_symbol_picker = false;
    use_keyboard = false;
    needs_full_redraw = true;
    redraw();
    return;
  }
  if (fid == 103) {  // 取消
    commitT9Pending();
    pressed_ctl = 103;
    drawPasswordFuncKeys(103);
    startScan();
    redraw();
    return;
  }

  if (t9_symbol_picker) {
    int sidx = -1;
    if (hitSymbolCell(x, y, sidx)) {
      drawOneSymbol(sidx, true);
      pressed_ctl = 200 + sidx;
      t9_held_key = -1;
      if (sidx == kSymCount) {
        t9_symbol_picker = false;
        pressed_ctl = -1;
        lcd.fillRect(0, kKeyOy - 1, kScreenW, kFnY - (kKeyOy - 1), TFT_BLACK);
        drawKeyboardKeys();
      } else if (password_buf.length() < 63) {
        password_buf += kSymSet[sidx];
        t9_has_pending = false;
        drawPasswordField();
      }
    }
    return;
  }

  int idx = -1;
  if (hitKeyCell(x, y, idx)) {
    drawOneKey(idx, true);
    pressed_ctl = idx;
    t9_held_key = idx;
    t9_key_down_ms = millis();
    t9_long_fired = false;
    t9TapKey(idx);
  }
}

void handleFailedTouch(int x, int y) {
  if (hit(btn_touch_header, x, y)) {
    flashButton(btn_touch_header);
    enterTouchTest();
    redraw();
    return;
  }
  if (hit(btn_rescan, x, y)) {
    flashButton(btn_rescan);
    startScan();
    redraw();
  } else if (hit(btn_cancel, x, y) && wifi_connected) {
    flashButton(btn_cancel);
    ui_state = ST_CLOCK;
    needs_full_redraw = true;
    redraw();
  }
}

void handleClockTouch(int x, int y) {
  if (hit(btn_change_wifi, x, y)) {
    flashButton(btn_change_wifi);
    startScan();
    redraw();
    return;
  }
  if (hit(btn_touch_test, x, y)) {
    flashButton(btn_touch_test);
    enterTouchTest();
    redraw();
  }
}

void handleTouch() {
  int x, y;
  bool down = lcd.getTouch(&x, &y);
  if (!down) {
    if (touch_held && ui_state == ST_WIFI_PASSWORD) {
      t9_held_key = -1;
      t9_long_fired = false;
      clearKeyHighlight();
    }
    touch_held = false;
    return;
  }
  if (touch_held) {
    // 長按由 pollT9() 處理；touch_held 避免誤觸重複，唔會打斷同一粒掣嘅多擊
    return;
  }
  // 已用 touch_held 濾重複點；短間隔只係防止鬆手後即刻再入，唔會擋住 T9 連撳同一粒
  if (millis() - last_touch_ms < 40) {
    return;
  }
  touch_held = true;
  last_touch_ms = millis();

  switch (ui_state) {
    case ST_CLOCK:
      handleClockTouch(x, y);
      break;
    case ST_WIFI_LIST:
      handleWifiListTouch(x, y);
      break;
    case ST_WIFI_PASSWORD:
      handlePasswordTouch(x, y);
      break;
    case ST_FAILED:
      handleFailedTouch(x, y);
      break;
    case ST_TOUCH_TEST:
      handleTouchTestTouch(x, y);
      break;
    default:
      break;
  }
}

void handleKey() {
  bool pressed = digitalRead(kKeyPin) == LOW;
  // GPIO35 無內建上拉，按下先當有動作；未接低電平時保持唔理
  // 官方 Factory UI 標咗 Key = GPIO35，有啲板係低電平觸發
  static unsigned long last_edge = 0;
  if (!pressed) {
    last_key = false;
    return;
  }
  if (last_key) {
    return;
  }
  if (millis() - last_edge < 400) {
    return;
  }
  last_key = true;
  last_edge = millis();
  if (ui_state == ST_CLOCK || ui_state == ST_FAILED || ui_state == ST_CONNECTING) {
    startScan();
    redraw();
  }
}

void setup() {
  Serial.begin(115200);
  delay(200);

  pinMode(kKeyPin, INPUT);
  pinMode(kSharedReset, OUTPUT);
  digitalWrite(kSharedReset, LOW);
  delay(20);
  digitalWrite(kSharedReset, HIGH);
  delay(50);

  lcd.init();
  lcd.setRotation(1);  // 橫向 320x240，方便睇鐘
  lcd.setBrightness(128);
  lcd.fillScreen(TFT_BLACK);
  {
    int tx, ty;
    lcd.getTouch(&tx, &ty);  // 觸發 LovyanGFX 初始化觸控晶片
  }
  disableTouchAutoSleep();

  loadWifi();
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);

  if (saved_ssid.length()) {
    beginConnect(saved_ssid, saved_pass);
  } else {
    startScan();
  }
  redraw();
}

void pollPortal() {
  if (!portal_active) {
    return;
  }
  for (int i = 0; i < 2; ++i) {
    dns.processNextRequest();
    web.handleClient();
  }
  if (portal_got_password) {
    portal_got_password = false;
    applyPasswordAndConnect();
  }
}

void loop() {
  pollPortal();
  handleTouch();
  pollT9();
  handleKey();
  pollScan();
  pollPortal();

  if (millis() - last_sleep_kick >= 2000) {
    last_sleep_kick = millis();
    kickTouchAutoSleep();
  }

  if (ui_state == ST_CONNECTING) {
    if (WiFi.status() == WL_CONNECTED) {
      wifi_connected = true;
      startNtp();
      ui_state = ST_CLOCK;
      needs_full_redraw = true;
      Serial.print("Wi-Fi connected, IP ");
      Serial.println(WiFi.localIP());
      redraw();
    } else if (millis() - connect_started > 20000) {
      wifi_connected = false;
      ui_state = ST_FAILED;
      needs_full_redraw = true;
      Serial.println("Wi-Fi connect timeout");
      redraw();
    }
  }

  if (ui_state == ST_CLOCK && wifi_connected && WiFi.status() != WL_CONNECTED) {
    wifi_connected = false;
    ui_state = ST_FAILED;
    needs_full_redraw = true;
    redraw();
  }

  if (ui_state == ST_TOUCH_TEST) {
    updateTouchTest();
  }

  if (millis() - last_clock_update >= 500) {
    last_clock_update = millis();
    if (ui_state == ST_CLOCK) {
      drawClock();
    } else if (ui_state == ST_CONNECTING) {
      drawBootOrConnecting();
    } else if (ui_state == ST_WIFI_PASSWORD && !use_keyboard && portal_active) {
      int n = WiFi.softAPgetStationNum();
      if (n != last_ap_clients) {
        last_ap_clients = n;
        drawPortalScreen();
      }
    }
  }
}
