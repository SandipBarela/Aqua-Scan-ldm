#include <Wire.h>
#include <LiquidCrystal_I2C.h>

#define I2C_SDA 21
#define I2C_SCL 22

#define TURBIDITY_PIN 34
#define TDS_PIN       35

#define VREF 3.3
#define ADC_RESOLUTION 4095.0

// Air Baseline Thresholds
const float ADC_TURB_AIR_THRESHOLD = 1800.0;
const float ADC_CLEAR_WATER        = 2400.0;
const float ADC_TDS_DRY_THRESHOLD  = 200.0;

LiquidCrystal_I2C lcd(0x27, 16, 2);

int currentParticleCount = 0;
unsigned long lastSendTime = 0;

float getAverageADC(int pin, int samples = 50) {
  long sum = 0;
  for (int i = 0; i < samples; i++) {
    sum += analogRead(pin);
    delayMicroseconds(200);
  }
  return (float)sum / (float)samples;
}

void setup() {
  Serial.begin(115200);

  Wire.begin(I2C_SDA, I2C_SCL);
  lcd.init();
  lcd.backlight();

  analogSetAttenuation(ADC_11db);

  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("AQUA-SCAN 9000");
  lcd.setCursor(0, 1);
  lcd.print("System Ready...");
  delay(1200);
  lcd.clear();
}

void loop() {
  // 1. Listen for Particle Count sent back from Python
  if (Serial.available() > 0) {
    String input = Serial.readStringUntil('\n');
    input.trim();
    if (input.startsWith("PARTICLE_COUNT:")) {
      currentParticleCount = input.substring(15).toInt();
    } else if (input.length() > 0 && isDigit(input.charAt(0))) {
      currentParticleCount = input.toInt();
    }
  }

  // 2. Read Sensors and Stream to Python every 1000ms
  if (millis() - lastSendTime >= 1000) {
    lastSendTime = millis();

    // Turbidity calculation
    float rawTurb = getAverageADC(TURBIDITY_PIN, 50);
    float clarityPercent;
    if (rawTurb < ADC_TURB_AIR_THRESHOLD) {
      clarityPercent = 1.0;
    } else {
      clarityPercent = ((rawTurb - ADC_TURB_AIR_THRESHOLD) / (ADC_CLEAR_WATER - ADC_TURB_AIR_THRESHOLD)) * 100.0;
      if (clarityPercent > 100.0) clarityPercent = 100.0;
      if (clarityPercent < 1.0)   clarityPercent = 1.0;
    }

    // TDS calculation
    float rawTDS = getAverageADC(TDS_PIN, 50);
    float v = rawTDS * (VREF / ADC_RESOLUTION);
    float tdsPpm = 1.0;

    if (rawTDS >= ADC_TDS_DRY_THRESHOLD) {
      float calculatedPpm = (133.42 * pow(v, 3) 
                           - 255.86 * pow(v, 2) 
                           + 857.39 * v) * 0.5;
      if (calculatedPpm < 1.0) calculatedPpm = 1.0;
      if (calculatedPpm > 1200.0) calculatedPpm = 1200.0;
      tdsPpm = calculatedPpm;
    }

    // Single machine-readable protocol line for Python
    Serial.print("DATA:");
    Serial.print((int)clarityPercent);
    Serial.print(",");
    Serial.println((int)tdsPpm);

    // Update 16x2 LCD
    lcd.setCursor(0, 0);
    if (currentParticleCount > 0) {
      lcd.print("PLASTIC: ");
      lcd.print(currentParticleCount);
      lcd.print(" pcs  ");
    } else {
      lcd.print("STATUS: CLEAN   ");
    }

    char row2[17];
    snprintf(row2, sizeof(row2), "T:%3d%% D:%4dppm", (int)clarityPercent, (int)tdsPpm);
    lcd.setCursor(0, 1);
    lcd.print(row2);
  }
}