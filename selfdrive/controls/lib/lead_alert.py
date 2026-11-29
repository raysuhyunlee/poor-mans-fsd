from cereal import car

EventName = car.CarEvent.EventName

MIN_SPEED = 5.          # m/s, no alerts below ~18 km/h
MIN_MODEL_PROB = 0.5
STOP_GAP = 4.           # m, gap to keep when matching lead speed

# "start braking" (prompt, only when not watching the road)
PROMPT_TTC = 4.0        # s
PROMPT_DECEL = 1.5      # m/s^2 required to avoid closing below STOP_GAP

# "too close" (warningSoft)
CLOSE_TTC = 2.5         # s
CLOSE_DECEL = 3.5       # m/s^2

ON_FRAMES = 10          # 0.1 s at 100 Hz
OFF_FRAMES = 100        # 1 s hysteresis so the sound doesn't chatter


class LeadAlert:
  def __init__(self):
    self.prompt_cnt = 0
    self.close_cnt = 0
    self.prompt_active = False
    self.close_active = False

  @staticmethod
  def _attentive(dm):
    return dm.faceDetected and not dm.isDistracted

  def update(self, CS, lead, dm):
    prompt = close = False
    if CS.vEgo > MIN_SPEED and lead.status and lead.modelProb > MIN_MODEL_PROB and \
       not CS.brakePressed and not CS.gasPressed:
      d = max(lead.dRel, 0.1)
      closing = max(CS.vEgo - lead.vLead, 0.)
      ttc = d / closing if closing > 0.1 else 1e3
      a_req = closing ** 2 / (2. * max(d - STOP_GAP, 0.1)) if closing > 0. else 0.

      close = ttc < CLOSE_TTC or a_req > CLOSE_DECEL
      if not self._attentive(dm):
        prompt = ttc < PROMPT_TTC or a_req > PROMPT_DECEL

    self.close_active, self.close_cnt = self._hyst(close, self.close_active, self.close_cnt)
    self.prompt_active, self.prompt_cnt = self._hyst(prompt, self.prompt_active, self.prompt_cnt)

    if self.close_active:
      return EventName.leadTooClose
    if self.prompt_active:
      return EventName.leadBrakePrompt
    return None

  @staticmethod
  def _hyst(cond, active, cnt):
    cnt = (cnt + 1 if cond else 0) if not active else (0 if cond else cnt + 1)
    if not active and cnt >= ON_FRAMES:
      return True, 0
    if active and cnt >= OFF_FRAMES:
      return False, 0
    return active, cnt
