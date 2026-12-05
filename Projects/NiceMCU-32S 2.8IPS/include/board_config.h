#pragma once

// NiceMCU-32S-DEV_2.8IPS pinout from the official factory firmware:
// https://github.com/NiceMCU-01/NiceMCU-32S-DEV_2.8IPS

constexpr int kDisplayMosi = 13;
constexpr int kDisplayClock = 14;
constexpr int kDisplayChipSelect = 15;
constexpr int kDisplayDataCommand = 12;
constexpr int kSharedReset = 2;
constexpr int kBacklight = 25;

constexpr int kTouchSda = 33;
constexpr int kTouchScl = 32;
constexpr int kTouchInterrupt = 36;
constexpr uint8_t kTouchAddress = 0x15;

constexpr int kKeyPin = 35;  // factory UI "Key", input-only

constexpr uint16_t kPanelWidth = 240;
constexpr uint16_t kPanelHeight = 320;
