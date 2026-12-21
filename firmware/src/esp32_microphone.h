// An analog microphone on an ESP32 ADC1 pin (PIN_MIC), behind duet::MicrophoneHal: the
// SP805E controller's own (boards/sp805e). The ADC samples it at MIC_RATE in the
// background (ESP-IDF's continuous mode: DMA, no CPU), and mic_read hands the ears what
// arrived since. Base is the rest of the board's HAL. The file that includes this brings
// the board's pins first.
//
// The ADC is set up only while the board listens (mic_start to mic_stop), which gives the
// driver's pool back between listenings. Set up at power-on instead, the board's web
// server sent a 7.5 KB page's headers but never its body (the bench build, without it,
// sent the page at once).
//
// A sample's time comes from its count since the start, at MIC_RATE. When the loop falls
// so far behind that the driver drops samples, the count starts again from the time of
// the read; the ears then take up the new times (duet_hearing: lost audio).
#pragma once
#include <Arduino.h>
#include <esp_adc/adc_continuous.h>
#include <esp_timer.h>

#include "duet_hal.hpp"
#include "rig.h"

template <class Base>
class Esp32Microphone : public Base {
 public:
  void mic_start() override {
    adc_continuous_handle_cfg_t handle_config = {};
    handle_config.max_store_buf_size = kPoolBytes;
    handle_config.conv_frame_size = kFrameBytes;
    handle_config.flags.flush_pool = 1;  // when full, the oldest go: see lost_
    ESP_ERROR_CHECK(adc_continuous_new_handle(&handle_config, &adc_));
    adc_unit_t unit;
    adc_channel_t channel;
    ESP_ERROR_CHECK(adc_continuous_io_to_channel(PIN_MIC, &unit, &channel));
    adc_digi_pattern_config_t pattern = {};
    pattern.atten = ADC_ATTEN_DB_12;  // 0 to 3.1 V: the microphone's amplifier swings about mid-rail
    pattern.channel = channel;
    pattern.unit = unit;
    pattern.bit_width = SOC_ADC_DIGI_MAX_BITWIDTH;
    adc_continuous_config_t config = {};
    config.pattern_num = 1;
    config.adc_pattern = &pattern;
    config.sample_freq_hz = MIC_RATE;
    config.conv_mode = ADC_CONV_SINGLE_UNIT_1;
    config.format = ADC_DIGI_OUTPUT_FORMAT_TYPE1;
    ESP_ERROR_CHECK(adc_continuous_config(adc_, &config));
    adc_continuous_evt_cbs_t callbacks = {};
    callbacks.on_pool_ovf = on_lost;
    ESP_ERROR_CHECK(adc_continuous_register_event_callbacks(adc_, &callbacks, this));
    ESP_ERROR_CHECK(adc_continuous_start(adc_));
    restart_count(esp_timer_get_time());
  }
  void mic_stop() override {
    ESP_ERROR_CHECK(adc_continuous_stop(adc_));
    ESP_ERROR_CHECK(adc_continuous_deinit(adc_));
    adc_ = nullptr;
  }

  size_t mic_read(int16_t* out, size_t max, int64_t& first_us) override {
    uint8_t raw[kFrameBytes];
    uint32_t bytes = 0;
    uint32_t want = std::min<uint32_t>(sizeof raw, max * SOC_ADC_DIGI_RESULT_BYTES);
    // ESP-IDF answers a timeout only when it has nothing (a part of `want` is ESP_OK);
    // anything else is a misuse of the driver.
    esp_err_t read = adc_continuous_read(adc_, raw, want, &bytes, 0);
    if (read == ESP_ERR_TIMEOUT) return 0;
    ESP_ERROR_CHECK(read);
    if (lost_) {
      lost_ = false;
      restart_count(esp_timer_get_time() - static_cast<int64_t>(bytes / SOC_ADC_DIGI_RESULT_BYTES) * 1000000 / MIC_RATE);
    }
    first_us = start_us_ + count_ * 1000000 / MIC_RATE;
    size_t n = bytes / SOC_ADC_DIGI_RESULT_BYTES;
    const auto* results = reinterpret_cast<const adc_digi_output_data_t*>(raw);
    for (size_t i = 0; i < n; ++i) out[i] = centred(results[i].type1.data);
    count_ += static_cast<int64_t>(n);
    return n;
  }

 private:
  static constexpr uint32_t kFrameBytes = 256 * SOC_ADC_DIGI_RESULT_BYTES;  // one read
  static constexpr uint32_t kPoolBytes = 16 * kFrameBytes;                 // 0.19 s of sound

  static bool IRAM_ATTR on_lost(adc_continuous_handle_t, const adc_continuous_evt_data_t*,
                                void* self) {
    static_cast<Esp32Microphone*>(self)->lost_ = true;
    return false;
  }

  void restart_count(int64_t first_us) {
    start_us_ = first_us;
    count_ = 0;
  }

  // A 12-bit reading as sound: the amplifier's resting level taken out (a one-pole
  // high-pass, about 18 Hz at 22050 Hz), scaled to 16 bits.
  int16_t centred(uint32_t reading) {
    float x = static_cast<float>(reading) * 16.0f;
    float y = x - last_in_ + 0.995f * last_out_;
    last_in_ = x;
    last_out_ = y;
    return static_cast<int16_t>(std::max(-32768.0f, std::min(32767.0f, y)));
  }

  adc_continuous_handle_t adc_ = nullptr;
  volatile bool lost_ = false;
  int64_t start_us_ = 0;
  int64_t count_ = 0;
  float last_in_ = 0, last_out_ = 0;
};
