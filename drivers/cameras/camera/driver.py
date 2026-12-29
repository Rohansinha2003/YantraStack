from yantrastack.driver import serve
from yantrastack.drivers.camera import CameraDriver

if __name__ == "__main__":
    serve(CameraDriver())
