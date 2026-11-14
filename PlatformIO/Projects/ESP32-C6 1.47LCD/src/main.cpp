#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <WiFi.h>
#include <WebServer.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include <qrcode.h>
#include <time.h>
#include <wifi_provisioning/manager.h>
#include <wifi_provisioning/scheme_ble.h>

// ==================== LGFX 顯示驅動設定 ====================
class LGFX : public lgfx::LGFX_Device {
  lgfx::Panel_ST7789  _panel_instance;
  lgfx::Bus_SPI       _bus_instance;

public:
  LGFX() {
    {
      auto cfg = _bus_instance.config();
      cfg.spi_host = SPI2_HOST;
      cfg.spi_mode = 0;
      cfg.freq_write = 40000000;
      cfg.pin_sclk = 7;
      cfg.pin_mosi = 6;
      cfg.pin_miso = -1;
      cfg.pin_dc   = 15;
      _bus_instance.config(cfg);
      _panel_instance.setBus(&_bus_instance);
    }
    {
      auto cfg = _panel_instance.config();
      cfg.pin_cs           = 14;
      cfg.pin_rst          = 21;
      cfg.pin_busy         = -1;
      cfg.panel_width      = 172;
      cfg.panel_height     = 320;
      cfg.offset_x         = 34;
      cfg.offset_y         = 0;
      cfg.invert           = true;
      _panel_instance.config(cfg);
    }
    setPanel(&_panel_instance);
  }
};

LGFX lcd;
WebServer server(80);
Preferences prefs;

// 硬體 Pinout
const uint8_t LCD_BL_PIN = 22;
const uint8_t RGB_LED_PIN = 8;
const uint8_t BOOT_BUTTON_PIN = 9;

const char *pop = "123456";
const char *service_name = "ESP32C6_PROV";

// 全域狀態變數
bool wifi_connected = false;
bool prov_active = false;
int wifi_retry_count = 0;
unsigned long last_clock_update = 0;
uint8_t lcd_brightness = 200;
bool led_state = false;

// MQTT 設定變數 (儲存於 NVS)
String mqtt_server = "";
int mqtt_port = 1883;
String mqtt_user = "";
String mqtt_pass = "";

// Web App HTML 介面
const char HTML_INDEX[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>ESP32-C6 Control Panel</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #121212; color: #e0e0e0; margin: 0; padding: 20px; }
    .card { background: #1e1e1e; border-radius: 12px; padding: 20px; margin-bottom: 20px; box-shadow: 0 4px 10px rgba(0,0,0,0.5); }
    h2 { margin-top: 0; color: #00e676; font-size: 20px; }
    .btn { background: #2979ff; color: white; border: none; padding: 12px 20px; font-size: 16px; border-radius: 8px; cursor: pointer; width: 100%; margin-top: 10px; }
    .btn-off { background: #ff1744; }
    input { width: 100%; padding: 10px; margin: 8px 0 16px 0; background: #2c2c2c; border: 1px solid #444; border-radius: 6px; color: #fff; box-sizing: border-box; }
    label { font-size: 14px; color: #aaa; }
    .slider { width: 100%; margin: 15px 0; }
    .status-val { font-weight: bold; color: #00e676; }
  </style>
</head>
<body>
  <div class="card">
    <h2>Device Control</h2>
    <p>IP Address: <span id="ip" class="status-val">Loading...</span></p>
    <p>Wi-Fi Signal: <span id="rssi" class="status-val">--</span> dBm</p>
    
    <label>RGB LED State</label>
    <button id="ledBtn" class="btn" onclick="toggleLED()">Toggle LED</button>
    
    <br><br>
    <label>LCD Backlight Brightness</label>
    <input type="range" min="10" max="255" value="200" class="slider" id="brightSlider" onchange="setBrightness(this.value)">
  </div>

  <div class="card">
    <h2>MQTT Settings</h2>
    <label>MQTT Broker Host/IP</label>
    <input type="text" id="mqttHost" placeholder="e.g. 192.168.1.100">
    
    <label>Port</label>
    <input type="number" id="mqttPort" value="1883">
    
    <label>Username (Optional)</label>
    <input type="text" id="mqttUser">
    
    <label>Password (Optional)</label>
    <input type="password" id="mqttPass">
    
    <button class="btn" onclick="saveMQTT()">Save & Apply Settings</button>
  </div>

  <script>
    function fetchStatus() {
      fetch('/api/status')
        .then(res => res.json())
        .then(data => {
          document.getElementById('ip').innerText = data.ip;
          document.getElementById('rssi').innerText = data.rssi;
          document.getElementById('mqttHost').value = data.mqtt_server;
          document.getElementById('mqttPort').value = data.mqtt_port;
          document.getElementById('mqttUser').value = data.mqtt_user;
          document.getElementById('brightSlider').value = data.brightness;
          const btn = document.getElementById('ledBtn');
          if(data.led) {
            btn.innerText = "Turn LED OFF";
            btn.className = "btn btn-off";
          } else {
            btn.innerText = "Turn LED ON";
            btn.className = "btn";
          }
        });
    }

    function toggleLED() {
      fetch('/api/control', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ toggle_led: true })
      }).then(() => fetchStatus());
    }

    function setBrightness(val) {
      fetch('/api/control', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ brightness: parseInt(val) })
      });
    }

    function saveMQTT() {
      const payload = {
        server: document.getElementById('mqttHost').value,
        port: parseInt(document.getElementById('mqttPort').value),
        user: document.getElementById('mqttUser').value,
        pass: document.getElementById('mqttPass').value
      };
      fetch('/api/config', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload)
      }).then(() => alert('MQTT settings saved to NVS!'));
    }

    window.onload = fetchStatus;
  </script>
</body>
</html>
)rawliteral";

// ==================== NVS 讀寫邏輯 ====================
void loadMQTTConfig() {
  prefs.begin("mqtt_store", true);
  mqtt_server = prefs.getString("server", "");
  mqtt_port = prefs.getInt("port", 1883);
  mqtt_user = prefs.getString("user", "");
  mqtt_pass = prefs.getString("pass", "");
  prefs.end();
}

void saveMQTTConfig(String s, int p, String u, String pass) {
  prefs.begin("mqtt_store", false);
  prefs.putString("server", s);
  prefs.putInt("port", p);
  prefs.putString("user", u);
  prefs.putString("pass", pass);
  prefs.end();
  mqtt_server = s;
  mqtt_port = p;
  mqtt_user = u;
  mqtt_pass = pass;
}

// ==================== 繪製 QR Code ====================
void drawQRCode(const char *payload) {
  QRCode qrcode;
  uint8_t qrcodeData[qrcode_getBufferSize(3)];
  qrcode_initText(&qrcode, qrcodeData, 3, 0, payload);

  const int scale = 3;
  int qrSizePx = qrcode.size * scale;
  int startX   = (320 - qrSizePx) / 2;
  int startY   = 32;

  lcd.fillRect(startX - 6, startY - 4, qrSizePx + 12, qrSizePx + 8, TFT_WHITE);

  for (uint8_t y = 0; y < qrcode.size; y++) {
    for (uint8_t x = 0; x < qrcode.size; x++) {
      uint16_t color = qrcode_getModule(&qrcode, x, y) ? TFT_BLACK : TFT_WHITE;
      lcd.fillRect(startX + (x * scale), startY + (y * scale), scale, scale, color);
    }
  }
}

enum DispState { DS_NONE = -1, DS_CONNECTING = 0, DS_PROV = 1, DS_CONNECTED = 2, DS_FAILED = 3 };
static DispState last_state = DS_NONE;

// ==================== UI 繪製邏輯 (最小字體 Size 2) ====================
void updateDisplay() {
  DispState cur_state;
  if (wifi_connected)      cur_state = DS_CONNECTED;
  else if (prov_active)    cur_state = DS_PROV;
  else if (wifi_retry_count >= 5) cur_state = DS_FAILED;
  else                     cur_state = DS_CONNECTING;

  bool state_changed = (cur_state != last_state);

  lcd.startWrite();

  if (state_changed) {
    lcd.fillScreen(TFT_BLACK);
  }

  // 1. 頂部狀態列
  lcd.fillRect(0, 0, 320, 28, TFT_NAVY);
  lcd.setTextSize(2);
  lcd.setTextColor(TFT_WHITE, TFT_NAVY);
  lcd.setTextDatum(top_left);
  lcd.setCursor(6, 6);

  if (cur_state == DS_CONNECTED) {
    lcd.printf("WiFi: %s", WiFi.SSID().c_str());
  } else if (cur_state == DS_PROV) {
    lcd.print("BLE Pairing Active");
  } else {
    lcd.print("Connecting WiFi...");
  }

  // 2. 主區域繪製
  if (cur_state == DS_CONNECTED) {
    struct tm timeinfo;
    if (getLocalTime(&timeinfo)) {
      char timeStr[16], dateStr[16];
      strftime(timeStr, sizeof(timeStr), "%H:%M:%S", &timeinfo);
      strftime(dateStr, sizeof(dateStr), "%Y-%m-%d", &timeinfo);

      lcd.setTextDatum(middle_center);

      // 時間 (Size 4)
      lcd.setTextSize(4);
      lcd.setTextColor(TFT_YELLOW, TFT_BLACK);
      lcd.drawString(timeStr, 160, 58);

      // 日期 (Size 2)
      lcd.setTextSize(2);
      lcd.setTextColor(TFT_LIGHTGREY, TFT_BLACK);
      lcd.drawString(dateStr, 160, 102);

      // IP 位址 (Size 2 綠色)
      String ipStr = "IP: " + WiFi.localIP().toString();
      lcd.setTextColor(TFT_GREEN, TFT_BLACK);
      lcd.drawString(ipStr.c_str(), 160, 140);
    }
  }
  else if (cur_state == DS_PROV) {
    if (state_changed) {
      char qrPayload[128];
      snprintf(qrPayload, sizeof(qrPayload),
               "{\"ver\":\"v1\",\"name\":\"%s\",\"pop\":\"%s\",\"transport\":\"ble\"}",
               service_name, pop);
      drawQRCode(qrPayload);

      lcd.setTextSize(2);
      lcd.setTextColor(TFT_GREEN, TFT_BLACK);
      lcd.setTextDatum(bottom_center);
      lcd.drawString("PoP: 123456", 160, 165);
    }
  }
  else if (cur_state == DS_FAILED) {
    lcd.setTextDatum(middle_center);
    lcd.setTextSize(2);
    lcd.setTextColor(TFT_RED, TFT_BLACK);
    lcd.drawString("WiFi Connect Failed!", 160, 75);
    lcd.setTextColor(TFT_WHITE, TFT_BLACK);
    lcd.drawString("Restarting BLE...", 160, 120);
  }
  else { // DS_CONNECTING
    lcd.setTextDatum(middle_center);
    lcd.setTextSize(2);
    lcd.setTextColor(TFT_CYAN, TFT_BLACK);
    lcd.drawString("Connecting Saved WiFi", 160, 80);
    lcd.setTextColor(TFT_YELLOW, TFT_BLACK);
    lcd.drawString("Hold BOOT for BLE", 160, 125);
  }

  lcd.endWrite();
  last_state = cur_state;
}

// ==================== RESTful API 控制端點 ====================
void setupWebRoutes() {
  server.on("/", HTTP_GET, []() {
    server.send(200, "text/html", HTML_INDEX);
  });

  server.on("/api/status", HTTP_GET, []() {
    JsonDocument doc;
    doc["ip"] = WiFi.localIP().toString();
    doc["rssi"] = WiFi.RSSI();
    doc["brightness"] = lcd_brightness;
    doc["led"] = led_state;
    doc["mqtt_server"] = mqtt_server;
    doc["mqtt_port"] = mqtt_port;
    doc["mqtt_user"] = mqtt_user;

    String res;
    serializeJson(doc, res);
    server.send(200, "application/json", res);
  });

  // ArduinoJson v7 相容寫法
  server.on("/api/control", HTTP_POST, []() {
    if (server.hasArg("plain")) {
      JsonDocument doc;
      deserializeJson(doc, server.arg("plain"));

      if (!doc["toggle_led"].isNull()) {
        led_state = !led_state;
        digitalWrite(RGB_LED_PIN, led_state ? LOW : HIGH);
      }
      if (!doc["brightness"].isNull()) {
        lcd_brightness = doc["brightness"].as<uint8_t>();
        analogWrite(LCD_BL_PIN, lcd_brightness);
      }
      server.send(200, "application/json", "{\"status\":\"ok\"}");
    } else {
      server.send(400, "text/plain", "Bad Request");
    }
  });

  server.on("/api/config", HTTP_POST, []() {
    if (server.hasArg("plain")) {
      JsonDocument doc;
      deserializeJson(doc, server.arg("plain"));

      String s = doc["server"] | "";
      int p = doc["port"] | 1883;
      String u = doc["user"] | "";
      String pass = doc["pass"] | "";

      saveMQTTConfig(s, p, u, pass);
      server.send(200, "application/json", "{\"status\":\"saved\"}");
    } else {
      server.send(400, "text/plain", "Bad Request");
    }
  });

  server.begin();
  Serial.println("HTTP Web Server started on port 80!");
}

// ==================== BLE Provisioning 管理 ====================
void startNativeBLEProvisioning(bool force_reset = false) {
  WiFi.mode(WIFI_STA);
  wifi_prov_mgr_deinit();

  wifi_prov_mgr_config_t config = {};
  config.scheme = wifi_prov_scheme_ble;
  config.scheme_event_handler = WIFI_PROV_SCHEME_BLE_EVENT_HANDLER_FREE_BTDM;
  config.app_event_handler = WIFI_PROV_EVENT_HANDLER_NONE;

  esp_err_t err = wifi_prov_mgr_init(config);
  if (err != ESP_OK) return;

  if (force_reset) {
    wifi_prov_mgr_reset_provisioning();
  }

  bool is_prov = false;
  wifi_prov_mgr_is_provisioned(&is_prov);

  if (is_prov && !force_reset) {
    prov_active = false;
    wifi_prov_mgr_deinit();
    WiFi.begin();
  } else {
    prov_active = true;
    wifi_prov_mgr_start_provisioning(
            WIFI_PROV_SECURITY_1, (const void *)pop, service_name, NULL);
  }
}

// ==================== 系統事件處理 ====================
void SysProvEvent(arduino_event_t *sys_event) {
  switch (sys_event->event_id) {
    case ARDUINO_EVENT_WIFI_STA_GOT_IP:
      Serial.print("Wi-Fi Connected! IP: ");
      Serial.println(WiFi.localIP());
      wifi_connected = true;
      prov_active = false;
      wifi_retry_count = 0;
      
      configTime(8 * 3600, 0, "pool.ntp.org", "time.nist.gov");
      setupWebRoutes();
      break;

    case ARDUINO_EVENT_WIFI_STA_DISCONNECTED:
      wifi_connected = false;
      if (!wifi_connected) {
        wifi_retry_count++;
        if (wifi_retry_count >= 5) {
          wifi_retry_count = 0;
          startNativeBLEProvisioning(true);
        }
      }
      break;

    case ARDUINO_EVENT_PROV_CRED_FAIL:
      wifi_connected = false;
      wifi_retry_count = 0;
      startNativeBLEProvisioning(true);
      break;

    default:
      break;
  }
}

void setup() {
  Serial.begin(115200);
  while (!Serial && millis() < 3000) { delay(10); }

  pinMode(BOOT_BUTTON_PIN, INPUT_PULLUP);
  pinMode(LCD_BL_PIN, OUTPUT);
  analogWrite(LCD_BL_PIN, lcd_brightness);

  pinMode(RGB_LED_PIN, OUTPUT);
  digitalWrite(RGB_LED_PIN, HIGH);

  lcd.init();
  lcd.setRotation(1);
  lcd.fillScreen(TFT_BLACK);

  loadMQTTConfig();

  WiFi.onEvent(SysProvEvent);

  bool force_reset = (digitalRead(BOOT_BUTTON_PIN) == LOW);
  startNativeBLEProvisioning(force_reset);
}

void loop() {
  if (wifi_connected) {
    server.handleClient();
  }

  if (millis() - last_clock_update >= 500) {
    last_clock_update = millis();
    updateDisplay();
  }
}