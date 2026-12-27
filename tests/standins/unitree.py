"""A stand-in for a Unitree G1 or Go2, for tests without a robot.

It uses the maker's own library for the server side: the same service, messages and topics over real DDS. How it walks
is a simple calculation. It shows that the driver works with the maker's library. It does not show how a robot behaves.

    python unitree.py G1|Go2 INTERFACE DOMAIN        then one JSON object per line on standard input, answered with its state
"""

import json
import math
import random
import sys
import threading
import time

from unitree_sdk2py.core.channel import ChannelFactoryInitialize, ChannelPublisher
from unitree_sdk2py.g1.loco import g1_loco_api as g1
from unitree_sdk2py.go2.sport import sport_api as go2
from unitree_sdk2py.idl.default import (
    unitree_go_msg_dds__LowState_,
    unitree_go_msg_dds__SportModeState_,
    unitree_hg_msg_dds__LowState_,
)
from unitree_sdk2py.idl.unitree_go.msg.dds_ import LowState_, SportModeState_
from unitree_sdk2py.idl.unitree_hg.msg.dds_ import LowState_ as HgLowState_
from unitree_sdk2py.rpc.server import Server

model, interface, domain = sys.argv[1], sys.argv[2], int(sys.argv[3])
answers, sys.stdout = sys.stdout, sys.stderr  # the maker's library prints
world = {"fsm": 500, "mode": 0, "tilt": 0.0, "mute": False, "ignore": False, "coast": False, "refuse": 0}
x = y = heading = speed = turn = 0.0
wanted, until, waving = (0.0, 0.0), 0.0, 0.0
seen, top = [], 0.0
lock = threading.Lock()


def follow(vx, vyaw, lasts):
    global wanted, until
    if world["refuse"]:
        return world["refuse"], ""
    with lock:
        if not world["ignore"]:
            wanted, until = (vx, vyaw), time.monotonic() + lasts
    return 0, ""


class Robot(Server):
    def Init(self):
        def on(number, answer):
            def handle(parameter):
                p = json.loads(parameter or "{}")
                seen.append(number)
                return answer(p)
            self._RegistHandler(number, handle, False)
        if model == "G1":
            self._SetApiVersion(g1.LOCO_API_VERSION)
            on(g1.ROBOT_API_ID_LOCO_GET_FSM_ID, lambda p: (0, json.dumps({"data": world["fsm"]})))
            on(g1.ROBOT_API_ID_LOCO_SET_VELOCITY, lambda p: follow(p["velocity"][0], p["velocity"][2], p["duration"]))
            on(g1.ROBOT_API_ID_LOCO_SET_ARM_TASK, self.wave)
        else:
            self._SetApiVersion(go2.SPORT_API_VERSION)
            on(go2.SPORT_API_ID_BALANCESTAND, lambda p: (world.update(mode=1), (0, ""))[1])
            on(go2.SPORT_API_ID_MOVE, lambda p: follow(p["x"], p["z"], 1.0))
            on(go2.SPORT_API_ID_STOPMOVE, lambda p: follow(0.0, 0.0, 0.0))

    def wave(self, p):
        global waving
        if not world["ignore"]:
            waving = time.monotonic() + 1.5
        return 0, ""


def walk():
    global x, y, heading, speed, turn, top
    pose_topic, low_topic = ("rt/odommodestate", HgLowState_) if model == "G1" else ("rt/sportmodestate", LowState_)
    pose, low = ChannelPublisher(pose_topic, SportModeState_), ChannelPublisher("rt/lowstate", low_topic)
    pose.Init()
    low.Init()
    p, q = unitree_go_msg_dds__SportModeState_(), unitree_hg_msg_dds__LowState_() if model == "G1" else unitree_go_msg_dds__LowState_()
    dt, clock = 0.005, time.monotonic()
    while True:
        clock += dt
        time.sleep(max(0.0, clock - time.monotonic()))
        with lock:
            vx, vyaw = wanted if time.monotonic() < until or world["coast"] else (0.0, 0.0)
        speed += max(-1.2 * dt, min(1.2 * dt, vx - speed))
        turn += max(-3 * dt, min(3 * dt, vyaw - turn))
        top = max(top, abs(speed))
        heading += turn * dt
        x, y = x + speed * math.cos(heading) * dt, y + speed * math.sin(heading) * dt
        if world["mute"]:
            continue
        sway = 0.03 * math.sin(clock * 9) + random.gauss(0, 0.01)
        p.position = [x, y, 0.7]
        p.velocity = [speed * math.cos(heading) + sway, speed * math.sin(heading), 0.0]
        p.yaw_speed, p.mode, p.body_height = turn + sway, 3 if abs(speed) > 0.01 and world["mode"] in (0, 1) else world["mode"], 0.32
        h, t = heading / 2, world["tilt"] / 2
        p.imu_state.quaternion = [math.cos(h) * math.cos(t), math.cos(h) * math.sin(t), math.sin(h) * math.sin(t), math.sin(h) * math.cos(t)]
        q.imu_state.quaternion, q.imu_state.accelerometer, q.imu_state.gyroscope = p.imu_state.quaternion, [0.0, 0.0, 9.81], [0.0, 0.0, turn]
        for i in range(12):
            q.motor_state[i].q = 0.01 * i
        if model == "G1":
            for i in range(29):
                q.motor_state[i].temperature = [40, 41]
            q.motor_state[25].dq = 2.0 * math.sin(clock * 6) if time.monotonic() < waving else 0.0
        else:
            q.bms_state.soc, q.power_v = 77, 29.4
            for i in range(12):
                q.motor_state[i].temperature = 35 + (i == 3)
        pose.Write(p)
        low.Write(q)


ChannelFactoryInitialize(domain, interface)
robot = Robot("sport")
robot.Init()
robot.Start(False)
threading.Thread(target=walk, daemon=True).start()
print("ready", file=answers, flush=True)
for line in sys.stdin:
    world.update(json.loads(line))
    print(json.dumps({"x": x, "y": y, "heading": heading, "speed": speed, "turn": turn, "top": top, "seen": sorted(set(seen)), "count": len(seen), "mode": world["mode"]}), file=answers, flush=True)
