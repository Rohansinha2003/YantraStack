# Security

## Report a problem

**A weakness in the software.** Do not open a public issue for it. Use [Report a vulnerability](https://github.com/Rohansinha2003/YantraStack/security/advisories/new) on GitHub, which only the maintainers can read. If that page is not available, open an issue that says only that you have found a security problem, without any detail, and wait for an answer.

**A machine that moved when it should not have.** Use its emergency stop and keep everybody away from it. Then report it on the same page, even if nothing was damaged. Please add:

- the machine with its model and firmware, its driver, and the output of `yantra version`
- what was asked, what happened, and who or what stopped it
- the ID of the task, and what `yantra tasks show ID` says about it
- a backup (`yantra backup create`) and the log (`yantra logs`), if you may share them. A backup holds your history, your applications and hashes of passwords

YantraStack is a project in development. Nobody is on call, and no time for an answer is promised. Corrections are made for the newest version only.

## What is protected, and how

| | |
|---|---|
| **The runtime** | Listens on a Unix socket in a folder that only its user can open, and never on a network. Every connection signs in with a token first. The runtime checks the permission for each request itself, also for those that come through the API |
| **People** | Three roles: a viewer sees, an operator uses machines, an administrator changes the system. Passwords have at least 10 characters and are stored with scrypt. A wrong name takes as long as a wrong password. Five attempts to sign in, then one every 12 seconds |
| **Sessions and tokens** | 256 random bits, stored only as a hash. A session ends after 7 days, or 12 hours without use. Tokens for programs carry a role and an end |
| **The web service** | Refuses to listen on a network without encryption. Accepts only the host names it knows and requests from its own pages, limits the number and the size of requests, and sends a strict content policy. The cookie cannot be read by scripts. Studio loads nothing from other servers |
| **Applications** | Run in a sandbox with only the permissions in their manifest, which are shown before the installation. No application can commission or arm a machine or change a setting. See [the sandbox](docs/app-development.md#the-sandbox) |
| **Packages, firmware, models, updates** | Signed with Ed25519, with a hash for every file. Accepted only if a person has trusted the key on this computer. Updates of the system need a key whose name starts with `release`, are checked again by the program that installs them, and cannot go back to an older version by themselves |
| **Stored secrets** | An API key for Claude, for example, is encrypted with AES-256-GCM. The key is a file outside the database and outside the backups. Studio can replace a secret, but not show it |
| **The fleet** | A member trusts one certificate and proves itself with a key of its own. Its owner decides whether the hub may watch, stop or operate. A hub can never arm a machine or install anything. See [fleet.md](docs/fleet.md#what-the-hub-may-do) |
| **Language models** | Choose from lists, and never reach a machine. A picture or a text that tries to give orders can at most lead to a wrong choice from these lists, which a person sees before approving it. See [ai.md](docs/ai.md) |
| **The record** | Who allowed, armed, refused, installed or changed something is written down and kept for at least 30 days. There is no function to delete it |
| **An installed system** | The runtime and the web service run without root and with few rights, the firewall is closed except for SSH and Studio, there is no default password, and Ubuntu's security updates are installed daily |

## What is not protected

Decide with this list whether YantraStack fits your place.

- **Drivers are not in a sandbox.** They need the hardware, so they run with the rights of the runtime. Read a driver, or trust its publisher, before you install it.
- **Whoever controls the user of the runtime, or root, controls everything**, including the keys. Whoever has the computer in their hands does, too: there is no secured start of the system and no encryption of the disk.
- **The networks of the robots.** RTDE, URScript, DDS (ROS 2 and Unitree) and serial lines have no sign-in and no encryption. Anyone in the same network can give orders to the robot without YantraStack. Give a robot a cable or a network of its own.
- **The sandbox shares the kernel.** A fault in the kernel can open it. On a Mac it is also weaker than on Linux: an application cannot read your files, but it can read files of the system. Memory is checked once a second, so an application can exceed its limit for a moment.
- **The databases are not encrypted**, apart from the stored secrets. Neither are backups.
- **No second factor, no sign-in through a company account.**
- **A flood of requests** from many addresses can make Studio slow or unreachable. The runtime and the machines go on, but do not rely on Studio to stop something.
- **Certificates** that a computer makes for itself have to be compared by a person at the first visit. Whoever skips that can be deceived.
- **Nobody from outside has examined this software.** There was no penetration test.

## If you run it

1. Leave Studio reachable for this computer only, if nobody else needs it.
2. Give each person an account of their own, with the smallest role that is enough.
3. Put robots and their computers into a network of their own.
4. Sign your releases with your own key, and keep the private part on a computer that is not connected to the robots.
5. Install new versions. Look at the keys you trust from time to time (`yantra package trusted`), and take back what you no longer need (`yantra package distrust NAME`).
6. Take a person's account away when they leave: `yantra users remove NAME`. Their sessions end within ten seconds.

## If you change it

Permissions are checked in the runtime, not in the interface. A new operation needs a permission, a test that a viewer and an application without that permission are refused, and an entry in the audit record if it changes something. What comes from outside, such as a message of a robot, a file or an answer of a model, is checked before it is used. [CONTRIBUTING.md](CONTRIBUTING.md) has the rest.
