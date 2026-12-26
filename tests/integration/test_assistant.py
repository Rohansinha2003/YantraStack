"""From a request in words to a report. Every step crosses the real runtime, simulator and camera picture."""

import contextlib
import json
import subprocess
import time

import pytest
import yantrastack as y
from conftest import ROOT, binary, raises
from yantra_ai.assistant import Assistant, Store, report, stop
from yantra_ai.rehearsal import rehearse
from yantra_ai.scene import look


def add(runtime, name, driver="sim-arm", **config):
    runtime.call("devices.add", device=name, driver=driver, config={"speed": 0, **config})
    return y.Robot.connect(name, runtime)


@pytest.fixture
def arm(runtime):
    return add(runtime, "arm", model="six-axis")


class Scripted:
    """Stands in for a language model: gives a fixed answer, however wrong."""

    name = "scripted"

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def interpret(self, text, context):
        self.asked.append((text, context))
        return self.answer


def where(robot, thing):
    return robot.read("objects")["objects"][thing]["at"]


def done(assistant, robot, text, by="Asha"):
    p = assistant.propose(robot, text, by)
    assert p.state == "ready", (p.state, p.message)
    return assistant.run(assistant.approve(p.id, by), robot)


@pytest.mark.parametrize("model", ["six-axis", "scara", "gantry"])
def test_the_same_request_on_three_kinds_of_arm(runtime, home, model):
    robot = add(runtime, "arm", model=model)
    assistant = Assistant(home)
    p = assistant.propose(robot, "Find the red box and place it on the second shelf.", "Asha")
    assert (p.state, p.rehearsed, p.simulated) == ("ready", True, True), p.message
    assert [(s.capability, s.object, s.place, s.rehearsal["ok"]) for s in p.steps] == [("arm.pick_and_place", "red box", "shelf_2", True)]
    assert p.steps[0].rehearsal["duration_s"] > 1 and "x " in p.steps[0].text
    assert where(robot, "red_box") == "table", "a proposal and its rehearsal move nothing"
    ran = assistant.run(assistant.approve(p.id, "Asha"), robot)
    assert ran.state == "completed", ran.report
    assert where(robot, "red_box") == "shelf_2"
    assert ran.steps[0].confirmed is True, "the camera has to see it there"
    assert ran.report.startswith("Completed in simulation: 1 of 1 step") and "Approved by Asha" in ran.report
    task = runtime.call("tasks.get", task=ran.steps[0].task)
    assert task["state"] == "completed" and task["simulated"]
    assert Store(home).load(p.id).to_json() == json.loads(json.dumps(ran.to_json()))


def test_several_steps_and_a_place_that_fills_up(arm, home):
    assistant = Assistant(home)
    ran = done(assistant, arm, "Put the orange block on the first shelf and the blue block on the tray, then go home")
    assert [s.state for s in ran.steps] == ["completed"] * 3 and [s.confirmed for s in ran.steps] == [True, True, None]
    assert (where(arm, "orange_block"), where(arm, "blue_block")) == ("shelf_1", "tray")
    before = len(arm.runtime.call("tasks.list", device="arm"))
    full = assistant.propose(arm, "put everything on the first shelf")
    assert full.state == "impossible" and "Step" in full.message, full
    with raises("PROPOSAL_NOT_READY"):
        assistant.approve(full.id, "Asha")
    after = arm.runtime.call("tasks.list", device="arm")
    assert all(t["state"] in ("completed", "failed", "cancelled", "created") for t in after) and len(after) >= before


def test_a_mobile_robot_drives_where_it_is_asked(runtime, home):
    rover = add(runtime, "rover", "sim-mobile")
    assistant = Assistant(home)
    ran = done(assistant, rover, "Drive to station B, please")
    assert ran.state == "completed", ran.report
    assert ran.steps[0].text == "Go to: Station B"
    at, target = rover.read("base")["base"]["position"]["value"], rover.query("locations")["station_b"]["position"]["value"]
    assert abs(at[0] - target[0]) < 0.12 and abs(at[1] - target[1]) < 0.12
    assert assistant.propose(rover, "put the red box on station a").state == "question"


def test_a_humanoid_rehearses_every_step_before_it_takes_one(runtime, home):
    robot = add(runtime, "walker", "sim-humanoid")
    assistant = Assistant(home)
    p = assistant.propose(robot, "Go to station A and wave", "Asha")
    assert (p.state, p.rehearsed) == ("ready", True), p.message
    assert robot.read("base")["base"]["docked"], "only the copy has walked"
    ran = assistant.run(assistant.approve(p.id, "Asha"), robot)
    assert [(s.action, s.state) for s in ran.steps] == [("navigate", "completed"), ("wave", "completed")], ran.report
    assert ran.steps[0].duration_s == pytest.approx(ran.steps[0].rehearsal["duration_s"], abs=60) and robot.read("body")["body"]["balanced"]


def test_unclear_requests_and_wrong_answers_lead_to_questions(arm, home):
    assistant = Assistant(home)
    p = assistant.propose(arm, "put the block on the tray")
    assert p.state == "question" and "Which block" in p.message and not p.steps
    assert assistant.propose(arm, "what do you see?").state == "answered"
    for wrong in ({"steps": [{"action": "arm.move_joints", "object": 1, "place": "tray"}]}, {"steps": [{"action": "pick_and_place", "object": 77, "place": "tray"}]}, "rm -rf /", None):
        p = Assistant(home, Scripted(wrong)).propose(arm, "put the red box on the tray")
        assert p.state == "question" and not p.steps, p
    assert arm.runtime.call("tasks.list", device="arm") == []


def test_a_provider_only_ever_chooses(arm, home):
    number = next(i.number for i in look(arm).items if i.label == "green cylinder")
    model = Scripted({"steps": [{"action": "pick_and_place", "object": number, "place": "tray", "speed": 9, "pick": [0, 0, 9]}], "question": "", "answer": ""})
    p = Assistant(home, model).propose(arm, "tidy up")
    measured = next(i for i in p.seen if i["number"] == number)
    assert p.provider == "scripted" and p.steps[0].args == {"pick": {"value": pytest.approx(measured["position"]["value"], abs=1e-4), "unit": "m", "frame": "world"}, "destination": "tray"}
    text, context = model.asked[0]
    assert text == "tidy up" and context.robot["simulated"] is True


def test_nothing_runs_without_a_valid_approval(arm, home, monkeypatch):
    assistant = Assistant(home)
    p = assistant.propose(arm, "put the red box on the tray")
    with raises("NOT_APPROVED"):
        assistant.run(p, arm)
    with raises("NOT_APPROVED"):
        assistant.approve(p.id, "")
    with raises("HARDWARE_NOT_CONFIRMED"):
        assistant.approve(p.id, "Asha", simulation=False)
    assert assistant.reject(p.id, "Asha").state == "rejected"
    with raises("PROPOSAL_NOT_READY"):
        assistant.approve(p.id, "Asha")
    for ident in ("p-0-0", "../../config", "p-00000000000-zz"):
        with raises("UNKNOWN_PROPOSAL"):
            assistant.approve(ident, "Asha")
    p = assistant.propose(arm, "put the red box on the tray")
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 301)
    with raises("PROPOSAL_NOT_READY"):
        assistant.approve(p.id, "Asha")
    monkeypatch.undo()
    assert where(arm, "red_box") == "table"


def test_an_approval_does_not_outlive_the_scene_it_was_given_for(arm, home):
    assistant = Assistant(home)
    p = assistant.propose(arm, "put the red box on the tray", "Asha")
    arm.tasks.create("arm.pick_and_place", object_id="blue_block", destination="tray").run()
    ran = assistant.run(assistant.approve(p.id, "Asha"), arm)
    assert ran.state == "failed" and ran.steps[0].error["code"] == "STALE_PLAN", ran.report
    assert where(arm, "red_box") == "table" and "Stopped early" in ran.report


def test_stop_acts_at_once(runtime, home):
    slow = add(runtime, "slow", model="six-axis", speed=1)
    assistant = Assistant(home)
    task = slow.tasks.create("arm.pick_and_place", object_id="red_box", destination="shelf_2").start()
    p = assistant.propose(slow, "STOP!")
    assert p.state == "answered" and "Asked 1 task to stop" in p.message and "not an emergency stop" in p.message
    assert task.wait(20).state == "cancelled"
    assert "Nothing is running" in stop(slow)


def test_a_cancelled_step_ends_the_whole_proposal(runtime, home):
    slow = add(runtime, "slow", model="six-axis", speed=1)
    assistant = Assistant(home)
    p = assistant.approve(assistant.propose(slow, "put the red box on the tray and then go home").id, "Asha")
    asked = []

    def interrupt(number, fraction, stage):
        if fraction > 0.1 and not asked:
            asked.append(stop(slow))
    ran = assistant.run(p, slow, interrupt)
    assert [s.state for s in ran.steps] == ["cancelled", "skipped"] and ran.state == "failed", ran.report


def test_rehearsing_starts_from_the_present_and_changes_nothing(arm):
    arm.tasks.create("arm.pick_and_place", object_id="red_box", destination="shelf_1").run()
    before = arm.read("objects", "joints")
    trial = rehearse(arm, [("arm.pick_and_place", {"object_id": "red_box", "destination": "tray"}), ("arm.pick_and_place", {"object_id": "red_box", "destination": "nowhere"})])
    assert trial["possible"] and not trial["ok"]
    assert [s["ok"] for s in trial["steps"]] == [True, False] and trial["steps"][1]["error"]["code"] == "UNKNOWN_LOCATION"
    after = arm.read("objects", "joints")
    assert after["objects"]["red_box"]["at"] == "shelf_1"
    assert [j["value"] for j in after["joints"].values()] == pytest.approx([j["value"] for j in before["joints"].values()], abs=1e-3)


@contextlib.contextmanager
def board():
    """The firmware itself behind a virtual serial port. To the runtime this is a physical board."""
    process = subprocess.Popen([binary("firmware/host/yantra-micro-host"), "unit-1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        yield process.stdout.readline().strip()
    finally:
        process.kill()
        process.wait()


def test_hardware_needs_an_approval_that_says_hardware(runtime, home):
    with board() as port:
        runtime.call("devices.add", device="uno", driver="yantra-micro", config={"port": port})
        uno = y.Robot.connect("uno", runtime)
        assert not uno.simulated
        assistant = Assistant(home)
        p = assistant.propose(uno, "blink the light", "Asha")
        assert p.state == "ready" and not p.rehearsed and "Not rehearsed" in p.message
        with raises("HARDWARE_NOT_CONFIRMED"):
            assistant.approve(p.id, "Asha")
        ran = assistant.run(assistant.approve(p.id, "Asha", simulation=False), uno)
        assert ran.state == "completed" and "on hardware" in report(ran), ran.report
        runtime.call("devices.disconnect", device="uno")


def test_old_proposals_are_removed(home, monkeypatch):
    from yantra_ai import assistant as module
    monkeypatch.setattr(module, "KEEP", 3)
    store = Store(home)
    for i in range(5):
        store.save(module.Proposal(f"p-{i:011x}-00000000", int(time.time() * 1000), "x", "arm", True, "offline", ""))
    assert [p.id[2:13] for p in store.recent()] == [f"{i:011x}" for i in (4, 3, 2)]
    assert ROOT not in store.folder.parents
