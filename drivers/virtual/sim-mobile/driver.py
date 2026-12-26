from yantra_sim.mobile import FloorDriver, RoverDriver
from yantra_sim.quadruped import QuadrupedDriver
from yantrastack.driver import Json, serve


def choose(config: Json) -> FloorDriver:
    return QuadrupedDriver() if config.get("model") == "quadruped" else RoverDriver()


if __name__ == "__main__":
    serve(choose)
