from common.numpy_fast import clip
from selfdrive.car.hyundai import hyundaican
from selfdrive.car.hyundai.values import Buttons

# 비SCC 트림용 pseudo SCC: 일반크루즈를 CLU11 버튼(SET-/RES+)으로 조작함.
# - 운전자가 직접 SET-/RES+ 버튼으로 크루즈를 설정해야 작동 (스스로 크루즈를 켜지 않음)
# - 최고속도는 운전자의 버튼 조작으로만 바뀜
# - 설정중에는 앞차 거리에 따라 설정속도를 내림/올림 (브레이크 없음, 엔진브레이크만)
# - 브레이크로 해제되는 건 차량 기본동작, CRUISE_LAMP_S로 감지만 함
# CS.cruise_buttons에는 운전자가 누른 버튼만 들어옴 (openpilot이 보낸 CLU11은 포함되지 않음)

MIN_SET_KPH = 30.     # 일반크루즈 최저 설정속도
T_GAP = 1.5           # 앞차 목표 시간간격 (s)
STOP_DIST = 6.        # 앞차 목표 최소거리 (m)
DIST_GAIN = 0.3       # 거리오차(m) -> 속도보정(m/s)
BTN_ALIVE = 6         # 버튼 누르는 프레임 수
BTN_WAIT = 12         # 버튼 사이 대기 프레임 수
HOLD_FRAMES = 40      # 운전자가 이 이상 누르면 길게 누름으로 판단


class PseudoScc:
  def __init__(self, packer, car_fingerprint):
    self.packer = packer
    self.car_fingerprint = car_fingerprint
    self.user_kph = 0.  # 사람이 정한 크루즈 속도 (0 = 작동 안 함)
    self.set_kph = 0.   # 차량 설정속도 추정치 (버튼 1회 = 1km/h)
    self.resume_speeds = None  # 해제 직전의 (user_kph, set_kph), RES+로 복귀할 때 사용
    self.btn = Buttons.NONE
    self.btn_frames = 0
    self.wait_frames = 0
    self.driver_btn = Buttons.NONE       # 운전자가 지금 누르고 있는 버튼
    self.driver_btn_frames = 0
    self.driver_btn_lamp_s = False       # 누르기 시작할 때 이미 설정중이었는지
    self.driver_btn_last = Buttons.NONE  # 해제 이후 운전자가 마지막으로 누른 버튼
    self.lamp_s_prev = False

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

    self.update_driver_button(CS.cruise_buttons[-1], lamp_s, gas, v_kph)
    self.update_cruise_state(lamp_s, v_kph)
    if not CS.cruise_lamp_m:  # 메인 OFF: 차량도 설정속도를 잊음
      self.resume_speeds = None

    if not (CC.enabled and lamp_s and self.user_kph > 0):
      self.btn = Buttons.NONE
    elif self.driver_btn != Buttons.NONE:  # 운전자 조작 우선
      self.btn = Buttons.NONE
      self.wait_frames = BTN_WAIT
    else:
      self.update_button(CS, gas, v_kph, CC.hudControl, can_sends)

    CS.pseudo_scc_kph = self.user_kph
    CS.pseudo_scc_debug = "PSCC S={} user={:.0f} set={:.0f} tgt={:.0f}".format(
      int(lamp_s), self.user_kph, self.set_kph, self.target_kph(v_kph, CC.hudControl) if self.user_kph > 0 else 0)

  def update_driver_button(self, button, lamp_s, gas, v_kph):
    if button == self.driver_btn:
      self.driver_btn_frames += 1
      return

    # 설정중에 눌렀다 뗀 버튼을 최고속도에 반영 (크루즈를 켜는 버튼은 update_cruise_state에서 처리)
    released = self.driver_btn
    if released in (Buttons.RES_ACCEL, Buttons.SET_DECEL) and self.driver_btn_lamp_s and lamp_s:
      gas_set = released == Buttons.SET_DECEL and gas and v_kph > self.set_kph
      if self.driver_btn_frames >= HOLD_FRAMES or gas_set:  # 길게 누르거나 엑셀 밟고 SET-: 뗀 시점의 속도로 설정됨
        self.user_kph = self.set_kph = max(round(v_kph), MIN_SET_KPH)
      elif self.user_kph > 0:
        diff = 1 if released == Buttons.RES_ACCEL else -1
        self.user_kph = max(self.user_kph + diff, MIN_SET_KPH)
        self.set_kph = max(self.set_kph + diff, MIN_SET_KPH)

    self.driver_btn = button
    self.driver_btn_frames = 1
    self.driver_btn_lamp_s = lamp_s
    if button != Buttons.NONE:
      self.driver_btn_last = button

  def update_cruise_state(self, lamp_s, v_kph):
    if lamp_s and not self.lamp_s_prev:
      if self.driver_btn_last == Buttons.SET_DECEL:  # 현재속도로 설정
        self.user_kph = self.set_kph = max(round(v_kph), MIN_SET_KPH)
      elif self.driver_btn_last == Buttons.RES_ACCEL and self.resume_speeds is not None:  # 이전 속도로 복귀
        self.user_kph, self.set_kph = self.resume_speeds
    elif self.lamp_s_prev and not lamp_s:  # 브레이크/취소로 해제
      # 속도를 모르는 상태로 해제됐으면 이전 값도 믿을 수 없음
      self.resume_speeds = (self.user_kph, self.set_kph) if self.user_kph > 0 else None
      self.user_kph = 0.
      self.set_kph = 0.
      self.driver_btn_last = Buttons.NONE
    self.lamp_s_prev = lamp_s

  def update_button(self, CS, gas, v_kph, hud_control, can_sends):
    if self.btn != Buttons.NONE:
      can_sends.append(hyundaican.create_clu11_button(self.packer, 0, CS.clu11, self.btn, self.car_fingerprint))
      if self.btn_frames == 0:  # 중간에 끊겨도 차량은 이미 눌린 것으로 처리하므로 첫 프레임에 반영
        self.set_kph += 1 if self.btn == Buttons.RES_ACCEL else -1
      self.btn_frames += 1
      if self.btn_frames >= BTN_ALIVE:
        self.btn = Buttons.NONE
        self.wait_frames = BTN_WAIT
      return

    if self.wait_frames > 0:
      self.wait_frames -= 1
      return

    if gas:
      return

    target = self.target_kph(v_kph, hud_control)
    if target > self.set_kph:
      self.btn = Buttons.RES_ACCEL
    elif target < self.set_kph and self.set_kph > MIN_SET_KPH:
      self.btn = Buttons.SET_DECEL
    self.btn_frames = 0
