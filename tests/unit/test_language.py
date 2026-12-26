"""What the offline interpreter understands, and that it asks instead of guessing."""

import json

import pytest
import scenes
from scenes import BLUE, GREEN, ORANGE, RED
from yantra_ai.intent import ACTIONS, Intent, NotUnderstood, check
from yantra_ai.language import interpret, is_stop

arm, rover = pytest.fixture(scenes.arm), pytest.fixture(scenes.rover)


@pytest.mark.parametrize("text, expected", [
    ("Find the red box and place it on the second shelf.", [(RED, "shelf_2")]),
    ("Put the orange block on shelf 2", [(ORANGE, "shelf_2")]),
    ("put the orange block on shelf two please", [(ORANGE, "shelf_2")]),
    ("Pick up the green can and put it in the tray", [(GREEN, "tray")]),
    ("Could you please move the blue cube to the top shelf?", [(BLUE, "shelf_2")]),
    ("can you put the can on the tray", [(GREEN, "tray")]),
    ("take the red box to the lower shelf", [(RED, "shelf_1")]),
    ("I would like you to bring the red package to the 1st shelf", [(RED, "shelf_1")]),
    ("take the red box from the table and put it on the first shelf", [(RED, "shelf_1")]),
    ("put the orange box on the tray", [(ORANGE, "tray")]),  # there is only an orange block
    ("put the box on the tray", [(RED, "tray")]),
    ("put all blocks on the tray", [(BLUE, "tray"), (ORANGE, "tray")]),
    ("put both blocks on the first shelf", [(BLUE, "shelf_1"), (ORANGE, "shelf_1")]),
    ("Put everything on the tray", [(BLUE, "tray"), (ORANGE, "tray"), (RED, "tray"), (GREEN, "tray")]),
    ("put the smallest block on the tray", [(ORANGE, "tray")]),
    ("put the leftmost block on the tray", [(BLUE, "tray")]),
    ("Put the orange block on the first shelf and the blue block on the tray", [(ORANGE, "shelf_1"), (BLUE, "tray")]),
    ("Put the red box on the second shelf. Put the blue block on the first shelf.", [(RED, "shelf_2"), (BLUE, "shelf_1")]),
    ("put the red box on the tray, then go home", [(RED, "tray"), "go_home"]),
    ("grab the red box, place it on the tray and then put the green cylinder on shelf 1", [(RED, "tray"), (GREEN, "shelf_1")]),
    ("put the red box and the blue block on the tray", [(RED, "tray"), (BLUE, "tray")]),
    ("Move the orange, green and blue things to the first shelf", [(ORANGE, "shelf_1"), (GREEN, "shelf_1"), (BLUE, "shelf_1")]),
    ("put the red and blue boxes on the tray", [(RED, "tray"), (BLUE, "tray")]),
    ("put the blocks on the tray", [(BLUE, "tray"), (ORANGE, "tray")]),
    ("the red box, put it on the tray", [(RED, "tray")]),
    ("go home", ["go_home"]),
    ("Return to the home position", ["go_home"]),
    ("open the gripper", ["open_gripper"]),
    ("close your hand and go to the rest position", ["close_gripper", "go_home"]),
])
def test_requests_become_steps(arm, text, expected):
    intent = check_all(text, arm)
    assert intent.question == "", intent.question
    assert [(s.object, s.place) if s.action == "pick_and_place" else s.action for s in intent.steps] == expected


@pytest.mark.parametrize("text, says", [
    ("put the block on the tray", "Which block"),
    ("put the red box on the shelf", "First shelf, Second shelf"),
    ("put the red box on the third shelf", "First shelf, Second shelf"),
    ("put the purple box on the tray", "cannot see a purple box"),
    ("take the red box from the first shelf and put it on the tray", "cannot see a red box there"),
    ("put the red and the purple box on the tray", "cannot see a purple box"),
    ("put the red blue box on the tray", "red or blue"),
    ("put the red box and a block on the tray", "Which block"),
    ("pick up the red box, then put it and the blue block on the tray", 'instead of saying "it"'),
    ("pick up the red box", "Where should the red box go"),
    ("put it on the tray", "Which object"),
    ("do not put the red box on the tray", '"not"'),
    ("put everything except the red box on the tray", '"except"'),
    ("throw the red box at the tray", "'throw'"),
    ("put the red box on the tray very gently", "'very', 'gently'"),
    ("move the red box 10 cm to the left", "'10', 'cm'"),
    ("put the red box on the first shelf on the tray", "several places"),
    ("put the red box on the first shelf and then put it on the tray", "moved twice"),
    ("drive to the tray", "Where to?"),
    ("blink", "did not understand"),
    ("asdf qwer", "'asdf', 'qwer'"),
    ("hello", "'hello'"),
    ("...", "say what to do"),
])
def test_unclear_requests_lead_to_a_question(arm, text, says):
    try:
        intent = check_all(text, arm)
    except NotUnderstood as exc:
        assert says in str(exc)
        return
    assert not intent.steps and says in intent.question, intent


def test_questions_are_answered_without_moving(arm, rover):
    assert "4 objects" in check_all("What do you see?", arm).answer
    assert "blue block on the table" in check_all("describe the scene", arm).answer
    where = check_all("where is the green cylinder?", arm)
    assert where.answer.startswith("The green cylinder is on the table, at x 0.080") and not where.steps
    assert "battery: 0.92 (simulated)" in check_all("what is the battery level?", rover).answer
    arm.scene.items[2].place = "tray"
    assert "already there" in check_all("put the red box on the tray", arm).answer


@pytest.mark.parametrize("text, place", [("go to station a", "station_a"), ("Drive to station B, please", "station_b"), ("go charge", "dock"), ("return to the charging dock", "dock"), ("move to the shelf aisle", "shelf_aisle"), ("navigate to the aisle", "shelf_aisle")])
def test_a_mobile_robot_drives_to_places(rover, text, place):
    assert [(s.action, s.place) for s in check_all(text, rover).steps] == [("navigate", place)]


@pytest.mark.parametrize("text, steps", [("Go to station A and wave", [("navigate", "station_a"), ("wave", None)]), ("please stand up", [("stand", None)]), ("stand upright, then wave your hand and go to the dock", [("stand", None), ("wave", None), ("navigate", "dock")])])
def test_a_humanoid_waves_and_stands_up(rover, text, steps):
    rover.actions |= {n: ACTIONS[n] for n in ("stand", "wave")}
    assert [(s.action, s.place) for s in check_all(text, rover).steps] == steps


def test_a_robot_is_not_asked_for_what_it_cannot_do(rover):
    assert "cannot carry objects" in check_all("put the red box on station a", rover).question
    assert "'wave'" in check_all("wave", rover).question


def test_a_request_to_stop_is_recognized_first():
    assert all(is_stop(t) for t in ("stop", "Stop!", "please halt", "cancel that", "STOP NOW", "stop, don't move", "stop and go home", "Halt! Put it down"))
    assert not any(is_stop(t) for t in ("put the red box on the tray", "go to the bus stop", "stopwatch"))


def check_all(text, context):
    return check(json.loads(json.dumps(vars(i) | {"steps": [vars(s) for s in i.steps]})) if isinstance(i := interpret(text, context), Intent) else i, context)


# --- The gate every provider passes ---

@pytest.mark.parametrize("raw", [
    None, [], "text", {"steps": "all"}, {"steps": [1]}, {"steps": []},
    {"steps": [{"action": "arm.move_joints", "object": 1, "place": "tray"}]},
    {"steps": [{"action": "pick_and_place", "object": 9, "place": "tray"}]},
    {"steps": [{"action": "pick_and_place", "object": True, "place": "tray"}]},
    {"steps": [{"action": "pick_and_place", "object": "1", "place": "tray"}]},
    {"steps": [{"action": "pick_and_place", "object": 1, "place": "../../etc"}]},
    {"steps": [{"action": "pick_and_place", "object": 1, "place": None}]},
    {"steps": [{"action": "navigate", "object": None, "place": "tray"}]},
    {"steps": [{"action": "go_home"}] * 9},
])
def test_answers_outside_the_lists_are_refused(arm, raw):
    with pytest.raises(NotUnderstood):
        check(raw, arm)


def test_extra_fields_of_an_answer_have_no_effect(arm):
    intent = check({"steps": [{"action": "go_home", "object": 3, "place": "tray", "speed": 99, "joints": [1, 2]}], "code": "import os"}, arm)
    assert vars(intent.steps[0]) == {"action": "go_home", "object": None, "place": None}
