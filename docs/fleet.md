# Fleet

Several robots, each with its own computer, can report to one of them. That one, the hub, then shows their machines, tasks and events, and can stop them. Every computer with YantraStack can be a hub. No cloud service is involved.

A member stays complete without its hub: its tasks, applications, limits and Studio go on when the network or the hub is away.

> Stopping from the hub goes over a network and through software. It is not an emergency stop and does not replace one. Every robot needs its own, within reach of the people next to it.

## Add a computer

1. On the hub, open **Fleet** in Studio and choose **Add a computer**, or run `yantra fleet code`. Both show a command with a code that works once, for 15 minutes.
2. Run that command on the other computer. Give it a name of its own if you like:

```bash
yantra fleet join https://hub.local --code K7QM-2XRD --certificate 45e11717dc74… --name arm-cell-2 --allow stop
```

It appears on the hub after a few seconds.

A computer that made its own certificate cannot be verified by a public authority. The fingerprint after `--certificate` takes that place: the member talks only to a hub with exactly this certificate. If you leave it out, `yantra` shows you the fingerprint it found and asks you to compare it with the one that Studio shows on the hub. Programs that cannot ask are refused.

## What the hub may do

The owner of each member decides, when joining and at any time later (`yantra fleet allow LEVEL`, or Studio under Fleet on that computer):

| Level | The hub can |
|---|---|
| `watch` | see machines, tasks, applications, events and measurements |
| `stop` (normal) | also stop tasks and applications, and disarm machines |
| `operate` | also run tasks, start installed applications, connect and disconnect machines |

Never possible from a hub, at any level: commissioning, calibrating or arming a machine, changing settings or limits, installing applications, drivers, firmware or updates. That stays with the people at the machine.

A task from the hub goes through the same checks as one that is started on the member: capability, limits, workspace, ownership, and for physical machines whether somebody there has armed them. The member records who asked, for example `asha@hub`.

On the hub itself, a viewer sees the fleet, an operator can also use what the members allow, and an administrator adds and removes computers.

## What happens when the connection breaks

- The hub shows **No contact** 20 seconds after the last report, and the time of what it knows. It does not claim that a machine has stopped, because it cannot know that.
- A member that cannot reach the hub goes on working, and tries again with growing pauses of up to 30 seconds. Afterwards it hands in the events and tasks of the meantime, each exactly once.
- A request from the hub is valid for a few seconds. If a member receives it too late, it is not carried out. It is handed over once and never repeated, so that a machine does not move because of an old request. If no answer comes back, the hub says so: nobody knows whether it was carried out.
- A member with a wrong clock corrects its messages with the time of the hub, whose certificate it has checked.

## Leave, remove, move

- `yantra fleet leave` on the member, or **Leave** in Studio there. This works without the hub, too.
- **Remove from the fleet** on the hub. The key of the member is then refused, and the member stops reporting. What it had reported stays in the database.
- A new certificate on the hub, or a hub on a new computer, means that the members have to join again. Backups never contain a membership or its key.

## Which computers can be reached

An installed system ([operating-system.md](operating-system.md)) is reachable at `https://NAME.local`, unless you chose otherwise during the setup. Members only open connections to the hub. Nothing has to be opened on them.

On a computer where you run YantraStack from its folder, the service listens for this computer only. To use it as a hub, give it a certificate and start it for the network:

```bash
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
  -subj "/CN=hub.local" -addext "subjectAltName=DNS:hub.local" -keyout tls.key -out tls.crt

yantra start
.venv/bin/python -m yantra_api --host 0.0.0.0 --port 8443 --allow-host hub.local --tls-cert tls.crt --tls-key tls.key
```

It refuses to listen on a network without encryption.

## Try it on one computer

A second folder behaves like a second computer:

```bash
yantra studio                   # the hub
yantra fleet code               # shows the command for the next step
YANTRA_HOME=~/.yantra-two yantra fleet join http://127.0.0.1:8787 --code K7QM-2XRD --name two --allow operate
```

Both have the same simulated machines. End the second one with `YANTRA_HOME=~/.yantra-two yantra stop`, and delete `~/.yantra-two` if you no longer need it.

## Commands

| Command | Meaning |
|---|---|
| `yantra fleet` | The computers that report to this one, and to whom this one reports |
| `yantra fleet code` | A code for another computer |
| `yantra fleet join HUB --code CODE` | Report to another computer. `--certificate`, `--name`, `--allow` |
| `yantra fleet allow LEVEL` | Change what the hub may do here |
| `yantra fleet stop NAME` | Stop all tasks and applications of a member, and disarm its machines |
| `yantra fleet leave` | No longer report |

Programs use the same functions under `/api/v1/fleet`; the reference is in Studio under Console, API.

## How it works

Each member makes a key pair of its own when it joins, and the hub stores the public key. Every message is signed over its address, time and content, and every time is accepted once. Codes are stored as hashes only.

A member sends a report every 5 seconds: changes of its devices, drivers and applications, new tasks, events and audit records since the last number the hub has confirmed, and measurements of the computer. For requests it asks the hub and waits up to 20 seconds for an answer, so a request arrives without delay and without an open port.

`tests/integration/test_fleet.py` runs two computers with an encrypted connection and checks what this page promises, including lost connections, late requests, wrong certificates and repeated messages.

## Limits

- Tested with two computers on one machine. There is no measurement with many members or over a slow network yet.
- One level: a hub shows its members, not the members of its members.
- Live camera pictures and the 3D view are only in the Studio of the member itself.
