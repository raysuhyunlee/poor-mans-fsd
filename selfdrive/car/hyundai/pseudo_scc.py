from common.numpy_fast import clip
from selfdrive.car.hyundai import hyundaican
from selfdrive.car.hyundai.values import Buttons

# 비SCC 트림용 pseudo SCC: 일반크루즈를 CLU11 버튼(SET-/RES+)으로 조작함.
# - 크루즈 메인 ON, 미설정 상태에서 엑셀을 밟았다 떼면 그 속도로 SET
# - 설정중에는 앞차 거리에 따라 설정속도를 내림/올림 (브레이크 없음, 엔진브레이크만)
# - 브레이크로 해제되는 건 차량 기본동작, CRUISE_LAMP_S로 감지만 함

MIN_SET_KPH = 30.     # 일반크루즈 최저 설정속도
T_GAP = 1.5           # 앞차 목표 시간간격 (s)
STOP_DIST = 6.        # 앞차 목표 최소거리 (m)
DIST_GAIN = 0.3       # 거리오차(m) -> 속도보정(m/s)
BTN_ALIVE = 6         # 버튼 누르는 프레임 수
BTN_WAIT = 12         # 버튼 사이 대기 프레임 수
SET_TRIES = 5         # SET 시도 횟수 (램프가 안 켜지면 포기)


class PseudoScc:
  def __init__(self, packer, car_fingerprint):
    self.packer = packer
    self.car_fingerprint = car_fingerprint
    self.user_kph = 0.  # 사람이 정한 크루즈 속도
    self.set_kph = 0.   # 차량 설정속도 추정치 (버튼 1회 = 1km/h)
    self.set_tries = 0
    self.btn = Buttons.NONE
    self.btn_frames = 0
    self.btn_counts = False  # 설정중에 누른 버튼만 설정속도 추정에 반영
    self.wait_frames = 0
    self.gas_prev = False
    self.lamp_s_prev = False

  def reset(self):
    self.user_kph = 0.
    self.set_kph = 0.
    self.set_tries = 0
    self.btn = Buttons.NONE
    self.btn_frames = 0

  def target_kph(self, v_kph, hud_control):
    target = self.user_kph
    if hud_control.leadVisible and hud_control.objDist > 0:
      v_lead = v_kph / 3.6 + hud_control.objRelSpd
      desired_dist = v_kph / 3.6 * T_GAP + STOP_DIST
      lead_kph = (v_lead + DIST_GAIN * (hud_control.objDist - desired_dist)) * 3.6
      target = min(target, lead_kph)
    return clip(round(target), MIN_SET_KPH, self.user_kph)

  def update(self, CC, CS, can_sends):
    v_kph = CS.clu11["CF_Clu_Vanz"]
    gas = CS.out.gasPressed
    lamp_s = CS.cruise_lamp_s

    if not (CC.enabled and CS.cruise_lamp_m):
      self.reset()
    else:
      if lamp_s and not self.lamp_s_prev:  # SET 됨: 현재속도로 설정
        self.set_kph = round(v_kph)
        self.set_tries = 0
        if self.user_kph == 0:
          self.user_kph = self.set_kph
      elif self.lamp_s_prev and not lamp_s:  # 브레이크/취소로 해제
        self.reset()

      # 엑셀을 밟았다 떼면 그 속도로 크루즈 속도 설정
      if self.gas_prev and not gas and v_kph >= MIN_SET_KPH:
        self.user_kph = round(v_kph)
        self.set_tries = 0

      if CS.cruise_buttons[-1] == Buttons.NONE:
        self.update_button(CS, lamp_s, gas, v_kph, CC.hudControl, can_sends)

    self.gas_prev = gas
    self.lamp_s_prev = lamp_s
    CS.pseudo_scc_debug = "PSCC S={} user={:.0f} set={:.0f} tgt={:.0f}".format(
      int(lamp_s), self.user_kph, self.set_kph, self.target_kph(v_kph, CC.hudControl) if self.user_kph > 0 else 0)

  def update_button(self, CS, lamp_s, gas, v_kph, hud_control, can_sends):
    if self.btn != Buttons.NONE:
      can_sends.append(hyundaican.create_clu11_button(self.packer, 0, CS.clu11, self.btn, self.car_fingerprint))
      self.btn_frames += 1
      if self.btn_frames >= BTN_ALIVE:
        if self.btn_counts:
          self.set_kph += 1 if self.btn == Buttons.RES_ACCEL else -1
        self.btn = Buttons.NONE
        self.btn_frames = 0
        self.wait_frames = BTN_WAIT
      return

    if self.wait_frames > 0:
      self.wait_frames -= 1
      return

    if gas or self.user_kph == 0:
      return

    self.btn_counts = lamp_s
    if not lamp_s:
      if self.set_tries < SET_TRIES:
        self.btn = Buttons.SET_DECEL
        self.set_tries += 1
    else:
      target = self.target_kph(v_kph, hud_control)
      if target > self.set_kph:
        self.btn = Buttons.RES_ACCEL
      elif target < self.set_kph and self.set_kph > MIN_SET_KPH:
        self.btn = Buttons.SET_DECEL
