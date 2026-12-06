from cereal import car, log
from common.conversions import Conversions as CV
from common.params import Params

EventName = car.CarEvent.EventName
LaneChangeState = log.LateralPlan.LaneChangeState

STOP_GAP = 4.           # m, gap to keep when matching lead speed

# param name -> (default, scale to SI). Editable in Settings > Alert, reloaded every second.
PARAMS = {
  "LeadAlertMinSpeed": (18, CV.KPH_TO_MS),    # km/h
  "LeadAlertCloseTtc": (30, 0.1),             # s, "too close" (warningSoft)
  "LeadAlertCloseDecel": (35, 0.1),           # m/s^2 required to stop STOP_GAP behind the lead
  "LeadAlertHeadway": (8, 0.1),               # s of travel to the lead, 0 disables
  "LeadAlertPromptTtc": (40, 0.1),            # s, "start braking" (prompt)
  "LeadAlertPromptDecel": (15, 0.1),          # m/s^2
}
MIN_MODEL_PROB = 0.5
LOW_SPEED = 20. * CV.KPH_TO_MS
LOW_SPEED_SCALE = 0.7   # below LOW_SPEED, times x0.7 and decels /0.7
LANE_CHANGE_HOLD_FRAMES = 100   # 1 s after a lane change ends
RELOAD_FRAMES = 100     # 1 s at 100 Hz

ON_FRAMES = 10          # 0.1 s at 100 Hz
OFF_FRAMES = 100        # 1 s hysteresis so the sound doesn't chatter


class LeadAlert:
  def __init__(self):
    self.prompt_cnt = 0
    self.close_cnt = 0
    self.prompt_active = False
    self.close_active = False
    self.params = Params()
    self.frame = 0
    self.lane_change_hold = 0
    self.p = {k: d * scale for k, (d, scale) in PARAMS.items()}

  def _load_params(self):
    for k, (d, scale) in PARAMS.items():
      try:
        self.p[k] = int(self.params.get(k, encoding="utf8")) * scale
      except (TypeError, ValueError):
        self.p[k] = d * scale

  @staticmethod
  def _attentive(dm):
    return dm.faceDetected and not dm.isDistracted

  def update(self, CS, lead, dm, lat_plan):
    if self.frame % RELOAD_FRAMES == 0:
      self._load_params()
    self.frame += 1
    p = self.p

    # The lead switches to the target-lane car mid lane change, so stay quiet until it settles.
    if CS.leftBlinker or CS.rightBlinker or lat_plan.laneChangeState != LaneChangeState.off:
      self.lane_change_hold = LANE_CHANGE_HOLD_FRAMES
    elif self.lane_change_hold > 0:
      self.lane_change_hold -= 1
    if self.lane_change_hold > 0:
      self.close_active = self.prompt_active = False
      self.close_cnt = self.prompt_cnt = 0
      return None

    prompt = close = False
    if CS.vEgo > max(p["LeadAlertMinSpeed"], 0.1) and lead.status and lead.modelProb > MIN_MODEL_PROB:
      k = LOW_SPEED_SCALE if CS.vEgo < LOW_SPEED else 1.
      d = max(lead.dRel, 0.1)
      closing = max(CS.vEgo - lead.vLead, 0.)
      ttc = d / closing if closing > 0.1 else 1e3
      a_req = closing ** 2 / (2. * max(d - STOP_GAP, 0.1)) if closing > 0. else 0.
      headway = d / CS.vEgo

      close = ttc < p["LeadAlertCloseTtc"] * k or a_req > p["LeadAlertCloseDecel"] / k or \
              headway < p["LeadAlertHeadway"] * k
      # The brake prompt is only for a driver who is not watching the road.
      prompt = not self._attentive(dm) and \
               (ttc < p["LeadAlertPromptTtc"] * k or a_req > p["LeadAlertPromptDecel"] / k)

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
