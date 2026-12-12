/*
  MNFLTY payload controller (R25)

  Receives frames from the bridge over USB serial and drives two grippers
  and two pumps. The frame format and the payload/action table must match
  src/rov_gcs/mnflty/protocol.py:

    SOF(0xAA) LEN TYPE SEQ PAYLOAD... CRC_HI CRC_LO
    LEN = bytes in TYPE+SEQ+PAYLOAD. CRC-16/CCITT-FALSE over LEN..PAYLOAD.

  Safety: if no valid frame arrives for WATCHDOG_MS, everything is stopped.
*/
#include <Arduino.h>

// ---- protocol constants -----------------------------------------------------
const uint8_t SOF = 0xAA;
const uint8_t MAX_PAYLOAD = 16;

const uint8_t MSG_PING = 0x01;
const uint8_t MSG_COMMAND = 0x02;
const uint8_t MSG_PONG = 0x81;
const uint8_t MSG_REPLY = 0x82;
const uint8_t MSG_ERROR = 0x83;

const uint8_t PAYLOAD_GRIPPER_A = 1;
const uint8_t PAYLOAD_GRIPPER_B = 2;
const uint8_t PAYLOAD_PUMP_A = 3;
const uint8_t PAYLOAD_PUMP_B = 4;

const uint8_t ACT_STOP = 0;
const uint8_t ACT_OPEN = 1;
const uint8_t ACT_CLOSE = 2;
const uint8_t ACT_PUMP_ON = 3;

const uint8_t ST_OK = 0;
const uint8_t ST_UNKNOWN_PAYLOAD = 1;
const uint8_t ST_UNKNOWN_ACTION = 2;
const uint8_t ST_BAD_PARAM = 3;

const uint8_t ERR_BAD_CRC = 1;
const uint8_t ERR_BAD_LENGTH = 2;
const uint8_t ERR_UNKNOWN_TYPE = 3;

// ---- settings (edit for your wiring) ---------------------------------------
const unsigned long BAUD = 115200;
const unsigned long WATCHDOG_MS = 2000;      // stop everything after this much silence
const unsigned long PARTIAL_FRAME_MS = 50;   // give up on a half-received frame

//                        id: 0  1  2  3  4
const uint8_t PWM_PIN[5] = {0, 5, 6, 9, 10};  // gripper A, B, pump A, B (must be PWM pins)
const uint8_t DIR_PIN[5] = {0, 4, 7, 0, 0};   // grippers only

// ---- state ------------------------------------------------------------------
bool active[5] = {false, false, false, false, false};
unsigned long lastValidMs = 0;
unsigned long lastByteMs = 0;

enum RxState { WAIT_SOF, WAIT_LEN, WAIT_BODY };
RxState rxState = WAIT_SOF;
uint8_t rxBuf[MAX_PAYLOAD + 5];  // LEN, TYPE, SEQ, payload, CRC_HI, CRC_LO
uint8_t rxIdx = 0;
uint8_t rxNeed = 0;

// ---- helpers ----------------------------------------------------------------
uint16_t crc16(const uint8_t *data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (uint8_t b = 0; b < 8; b++) {
      crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
    }
  }
  return crc;
}

bool isGripper(uint8_t id) { return id == PAYLOAD_GRIPPER_A || id == PAYLOAD_GRIPPER_B; }
bool isPump(uint8_t id) { return id == PAYLOAD_PUMP_A || id == PAYLOAD_PUMP_B; }

void sendFrame(uint8_t type, uint8_t seq, const uint8_t *payload, uint8_t n) {
  uint8_t buf[MAX_PAYLOAD + 6];
  buf[0] = SOF;
  buf[1] = n + 2;
  buf[2] = type;
  buf[3] = seq;
  for (uint8_t i = 0; i < n; i++) buf[4 + i] = payload[i];
  uint16_t crc = crc16(buf + 1, n + 3);
  buf[4 + n] = crc >> 8;
  buf[5 + n] = crc & 0xFF;
  Serial.write(buf, n + 6);
}

void sendError(uint8_t seq, uint8_t code) { sendFrame(MSG_ERROR, seq, &code, 1); }

// ---- payload control --------------------------------------------------------
void stopAll() {
  for (uint8_t id = 1; id <= 4; id++) {
    analogWrite(PWM_PIN[id], 0);
    active[id] = false;
  }
}

bool anyActive() {
  for (uint8_t id = 1; id <= 4; id++) {
    if (active[id]) return true;
  }
  return false;
}

uint8_t validate(uint8_t id, uint8_t action, uint8_t power) {
  if (!isGripper(id) && !isPump(id)) return ST_UNKNOWN_PAYLOAD;
  bool actionOk = (action == ACT_STOP) ||
                  (isGripper(id) && (action == ACT_OPEN || action == ACT_CLOSE)) ||
                  (isPump(id) && action == ACT_PUMP_ON);
  if (!actionOk) return ST_UNKNOWN_ACTION;
  if (power > 100) return ST_BAD_PARAM;
  return ST_OK;
}

void drive(uint8_t id, uint8_t action, uint8_t power) {
  uint8_t pwm = (action == ACT_STOP) ? 0 : (uint8_t)map(power, 0, 100, 0, 255);
  if (isGripper(id) && action != ACT_STOP) {
    digitalWrite(DIR_PIN[id], action == ACT_CLOSE ? HIGH : LOW);
  }
  analogWrite(PWM_PIN[id], pwm);
  active[id] = pwm > 0;
}

// ---- frame handling ---------------------------------------------------------
void processFrame() {
  uint8_t len = rxBuf[0];
  uint16_t received = ((uint16_t)rxBuf[len + 1] << 8) | rxBuf[len + 2];
  if (crc16(rxBuf, len + 1) != received) {
    sendError(0, ERR_BAD_CRC);
    return;
  }
  lastValidMs = millis();
  uint8_t type = rxBuf[1];
  uint8_t seq = rxBuf[2];
  const uint8_t *payload = rxBuf + 3;
  uint8_t n = len - 2;

  if (type == MSG_PING) {
    sendFrame(MSG_PONG, seq, NULL, 0);
  } else if (type == MSG_COMMAND) {
    if (n != 3) {
      sendError(seq, ERR_BAD_LENGTH);
      return;
    }
    uint8_t status = validate(payload[0], payload[1], payload[2]);
    if (status == ST_OK) drive(payload[0], payload[1], payload[2]);
    uint8_t answer[3] = {payload[0], payload[1], status};
    sendFrame(MSG_REPLY, seq, answer, 3);
  } else {
    sendError(seq, ERR_UNKNOWN_TYPE);
  }
}

void feedByte(uint8_t b) {
  switch (rxState) {
    case WAIT_SOF:
      if (b == SOF) rxState = WAIT_LEN;
      break;
    case WAIT_LEN:
      if (b < 2 || b > 2 + MAX_PAYLOAD) {
        sendError(0, ERR_BAD_LENGTH);
        rxState = (b == SOF) ? WAIT_LEN : WAIT_SOF;  // a SOF here may start the real frame
      } else {
        rxBuf[0] = b;
        rxIdx = 1;
        rxNeed = b + 3;  // LEN byte + LEN bytes + 2 CRC bytes
        rxState = WAIT_BODY;
      }
      break;
    case WAIT_BODY:
      rxBuf[rxIdx++] = b;
      if (rxIdx == rxNeed) {
        processFrame();
        rxState = WAIT_SOF;
      }
      break;
  }
}

// ---- Arduino entry points ---------------------------------------------------
void setup() {
  for (uint8_t id = 1; id <= 4; id++) {
    pinMode(PWM_PIN[id], OUTPUT);
    if (DIR_PIN[id] != 0) pinMode(DIR_PIN[id], OUTPUT);
  }
  stopAll();
  Serial.begin(BAUD);
}

void loop() {
  while (Serial.available() > 0) {
    feedByte((uint8_t)Serial.read());
    lastByteMs = millis();
  }
  unsigned long now = millis();
  if (rxState != WAIT_SOF && now - lastByteMs > PARTIAL_FRAME_MS) {
    rxState = WAIT_SOF;  // a half-received frame that never finished
  }
  if (anyActive() && now - lastValidMs > WATCHDOG_MS) {
    stopAll();
  }
}