from common.numpy_fast import clip
from selfdrive.car.hyundai import hyundaican
from selfdrive.car.hyundai.values import Buttons

# 비SCC 트림용 pseudo SCC: 일반크루즈를 CLU11 버튼(SET-/RES+)으로 조작함.
# - 운전자가 직접 SET-/RES+ 버튼으로 크루즈를 설정해야 작동 (스스로 크루즈를 켜지 않음)
# - 최고속도는 운전자의 버튼 조작으로만 바뀜
# - 설정중에는 앞차 거리에 따라 설정속도를 내림/올림 (브레이크 없음, 엔진브레이크만)
# - 브레이크로 해제되는 건 차량 기본동작, CRUISE_LAMP_S로 감지만 함
# - 차량 설정속도는 LVR12 CF_Lvr_CruiseSet로 읽음
# CS.cruise_buttons에는 운전자가 누른 버튼만 들어옴 (openpilot이 보낸 CLU11은 포함되지 않음)

MIN_SET_KPH = 30.     # 일반크루즈 최저 설정속도
T_GAP = 1.5           # 앞차 목표 시간간격 (s)
STOP_DIST = 6.        # 앞차 목표 최소거리 (m)
DIST_GAIN = 0.3       # 거리오차(m) -> 속도보정(m/s)
BTN_ALIVE = 6         # 버튼 누르는 프레임 수
BTN_WAIT = 12         # 버튼 사이 대기 프레임 수
BTN_TIMEOUT = 100     # 누른 버튼이 설정속도에 반영되길 기다리는 최대 프레임 수
HOLD_FRAMES = 40      # 운전자가 이 이상 누르면 길게 누름으로 판단
SYNC_FRAMES = 50      # 운전자 조작/설정 후 설정속도(LVR12)를 최고속도에 반영하는 프레임 수


class PseudoScc:
  def __init__(self, packer, car_fingerprint):
    self.packer = packer
    self.car_fingerprint = car_fingerprint
    self.user_kph = 0.  # 사람이 정한 최고속도 (0 = 작동 안 함)
    self.btn = Buttons.NONE
    self.btn_frames = 0
    self.wait_frames = 0
    self.pending_set = None  # 보낸 버튼이 반영되기 전의 설정속도
    self.pending_frames = 0
    self.driver_btn_frames = 0
    self.sync_frames = 0
    self.sync_base = None    # 운전자가 누르기 시작할 때의 (user_kph, 설정속도)
    self.sync_long = False   # 길게 누름/엑셀+SET-: 설정속도를 그대로 최고속도로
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
    set_kph = CS.cruise_set_kph
    button = CS.cruise_buttons[-1]

    self.update_user_kph(lamp_s, set_kph, button, gas)

    if not (CC.enabled and lamp_s and self.user_kph > 0) or self.sync_frames > 0 or button != Buttons.NONE:
      self.btn = Buttons.NONE
      self.pending_set = None
      self.wait_frames = BTN_WAIT
    else:
      self.update_button(CS, set_kph, gas, v_kph, CC.hudControl, can_sends)

    CS.pseudo_scc_kph = self.user_kph
    CS.pseudo_scc_debug = "PSCC S={} user={:.0f} set={} tgt={:.0f}".format(
      int(lamp_s), self.user_kph, set_kph, self.target_kph(v_kph, CC.hudControl) if self.user_kph > 0 else 0)

  def update_user_kph(self, lamp_s, set_kph, button, gas):
    # 최고속도는 운전자 조작으로만 바뀜: 크루즈를 켜거나 버튼을 누른 직후 설정속도(LVR12)를 반영
    if not lamp_s:  # 브레이크/취소/메인 OFF로 해제
      self.user_kph = 0.
      self.sync_frames = 0
      self.sync_base = None
      self.sync_long = False
      self.driver_btn_frames = 0
      self.lamp_s_prev = False
      return

    if not self.lamp_s_prev:
      self.sync_frames = SYNC_FRAMES
    self.lamp_s_prev = True

    if button in (Buttons.RES_ACCEL, Buttons.SET_DECEL):
      if self.driver_btn_frames == 0 and self.sync_base is None and self.user_kph > 0:
        self.sync_base = (self.user_kph, set_kph)
      self.driver_btn_frames += 1
      if self.driver_btn_frames >= HOLD_FRAMES or (button == Buttons.SET_DECEL and gas):
        self.sync_long = True
      self.sync_frames = SYNC_FRAMES
    else:
      self.driver_btn_frames = 0

    if self.sync_frames > 0:
      self.sync_frames -= 1
      if set_kph > 0:
        if self.sync_base is None or self.sync_long:
          self.user_kph = float(set_kph)
        else:  # 짧게 누름: 앞차 때문에 낮춰둔 만큼은 유지하고 바뀐 만큼만 최고속도에 반영
          base_user, base_set = self.sync_base
          self.user_kph = max(base_user + set_kph - base_set, MIN_SET_KPH)
      if self.sync_frames == 0:
        self.sync_base = None
        self.sync_long = False

  def update_button(self, CS, set_kph, gas, v_kph, hud_control, can_sends):
    if self.btn != Buttons.NONE:
      can_sends.append(hyundaican.create_clu11_button(self.packer, 0, CS.clu11, self.btn, self.car_fingerprint))
      self.btn_frames += 1
      if self.btn_frames >= BTN_ALIVE:
        self.btn = Buttons.NONE
        self.pending_frames = 0
      return

    if self.pending_set is not None:  # 설정속도가 바뀔 때까지 기다림
      self.pending_frames += 1
      if set_kph != self.pending_set or self.pending_frames >= BTN_TIMEOUT:
        self.pending_set = None
        self.wait_frames = BTN_WAIT
      return

    if self.wait_frames > 0:
      self.wait_frames -= 1
      return

    if gas or set_kph <= 0:
      return

    target = self.target_kph(v_kph, hud_control)
    if target > set_kph:
      self.btn = Buttons.RES_ACCEL
    elif target < set_kph and set_kph > MIN_SET_KPH:
      self.btn = Buttons.SET_DECEL
    if self.btn != Buttons.NONE:
      self.btn_frames = 0
      self.pending_set = set_kph
