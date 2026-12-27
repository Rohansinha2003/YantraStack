# Containers, monitoring and a server

A container is good for a server, for a hub of a [fleet](fleet.md), and for trying YantraStack without installing anything else than Docker. For the computer of a robot use the [system image](operating-system.md): it has direct access to the hardware, updates that undo themselves, and a recovery mode.

Tested with Docker 29 and Compose 2.40 on Ubuntu 24.04 (ARM64). Not tested: x86-64, Docker Desktop, Podman, Kubernetes.

## One computer

```bash
git clone -b yantrastack-os https://github.com/Rohansinha2003/YantraStack.git && cd YantraStack
export COMPOSE_FILE=infrastructure/docker/compose.yaml
docker compose up --build --detach --wait
docker compose exec yantra yantra studio --no-browser
```

The last command prints an address that signs you in once. The simulated machines are registered. The first build took three minutes and gives an image of 1.1 GB.

| | |
|---|---|
| Studio and the API | `http://127.0.0.1:8787`, reachable from this computer only. Another port: `YANTRA_PORT=9000` |
| Your data | The volume `yantrastack_data`. `docker compose down` keeps it, `docker compose down --volumes` deletes it |
| The command line | `docker compose exec yantra yantra devices list` |
| Without simulated machines | `YANTRA_VIRTUAL_DEVICES=no` in the environment of the service |
| A USB board | `devices: ["/dev/ttyACM0:/dev/ttyACM0"]` and `group_add: [dialout]` for the service, in a file of your own. Not tested |

The container runs without root and without capabilities, on a file system that it cannot change. If the runtime or the API ends, the container ends, and Docker starts it again. As everywhere, nothing that was running is repeated.

### Applications inside the container

Installed applications need a sandbox, and Docker forbids building one inside a container. Without further steps they are refused with `NO_SANDBOX`; everything else works. To allow it:

```bash
export COMPOSE_FILE=infrastructure/docker/compose.yaml:infrastructure/docker/applications.yaml
# On Ubuntu 23.10 and newer, AppArmor has to allow it too. In this folder the profile is loaded at every start:
sudo install -m 644 infrastructure/docker/yantrastack-container.apparmor /etc/apparmor.d/yantrastack-container
sudo apparmor_parser --replace /etc/apparmor.d/yantrastack-container
export YANTRA_APPARMOR=yantrastack-container
docker compose up --detach
```

This makes the wall around the container itself thinner. [applications.yaml](../infrastructure/docker/applications.yaml) says what exactly is allowed.

## Monitoring

```bash
export COMPOSE_FILE=infrastructure/docker/compose.yaml:infrastructure/monitoring/compose.yaml
docker compose up --build --detach --wait yantra
docker compose exec yantra yantra users token prometheus >infrastructure/monitoring/token
docker compose up --detach
```

| | |
|---|---|
| Grafana | <http://127.0.0.1:3000>, with a dashboard of machines, tasks, memory and requests. Anyone on this computer can look, nobody can change something |
| Prometheus | <http://127.0.0.1:9090>, with ten alerts, such as a lost machine or a task that ended without control |
| Jaeger | <http://127.0.0.1:16686>, the course of single requests through the API |

The alerts appear in Prometheus. To get a message, connect an [Alertmanager](https://prometheus.io/docs/alerting/latest/alertmanager/). More robots are added in [prometheus.yml](../infrastructure/monitoring/prometheus.yml), which has an example.

Simulated machines never cause an alert about lost machines or faulted tasks, and the dashboard keeps them apart from hardware.

The API gives its metrics at `/api/v1/metrics` to anyone with the role *viewer*, also without containers. For traces, set `OTEL_EXPORTER_OTLP_ENDPOINT`.

## A hub for a fleet

A server with TLS on port 443 and PostgreSQL. You need a name that leads to the server, and a certificate for it.

```bash
export COMPOSE_FILE=infrastructure/docker/compose.yaml:infrastructure/deployment/compose.yaml
cp infrastructure/deployment/hub.env.example .env      # fill it in: name, certificate, database password
docker compose up --build --detach --wait
docker compose exec yantra yantra users add asha --role admin
docker compose exec yantra yantra fleet code
```

The last command shows what to run on the first robot. [fleet.md](fleet.md) explains what a hub may do. The database is reachable from the service only, not from the network.

**Backups.** The data is in two places, so save both, and keep them somewhere else:

```bash
docker compose exec yantra yantra backup create                         # settings, applications, tasks of the hub itself
docker compose cp yantra:/var/lib/yantrastack/backups .
docker compose exec -T database pg_dump -U yantra yantra >database.sql  # people, members of the fleet, history
```

To put them back:

```bash
docker compose stop yantra
docker compose exec database dropdb -U yantra yantra
docker compose exec database createdb -U yantra yantra
docker compose exec -T database psql -U yantra --quiet yantra <database.sql
docker compose run --rm yantra yantra backup restore --yes NAME.zip     # a name from: yantra backup list
docker compose up --detach --wait
```

Secrets that you stored, such as an API key for Claude, are encrypted in the database. Their key is in neither of the two files, so on a new server you enter them again.

**A new version.** `git pull`, then `docker compose up --build --detach --wait`. The database is brought up to date at the start. There is no automatic way back: make a backup of both before.
