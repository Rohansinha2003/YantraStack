# A device that the YantraStack runtime knows.

string id
string driver
bool simulated            # everything it reports is calculated, and nothing physical moves
string link               # registered, connecting, online, offline or faulted
string manufacturer
string model
string firmware_version
string[] interfaces       # what kind of device it is, for example RoboticArm
string[] capabilities     # what it can do, for example arm.pick_and_place
bool armed                # physical motion is enabled right now
string fault_code         # empty without a fault
string fault_message
