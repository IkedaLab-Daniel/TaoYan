# Scanning the owner's network: design

Status: approved by the owner on 2026-12-24
Needs: lab targets and the chat; the MCP server for its last step

`(Owner)` marks what the owner decided. `(Call)` marks a choice made while designing, which the owner can still
change.

## Intent

The owner has two MacBooks on an isolated Wi-Fi. TaoYan on one of them should find the other, with its open ports and
what runs there. (Owner) The same answers an earlier question of theirs: "I have a VM running at [ip], find which
port the app is on, and which app and version it is."

Until now TaoYan never looked for machines or ports. This is a new kind of permission, not only a new check.

## Goals

- `taoyan scan` lists the devices in the owner's network with their names, open ports and services.
- `taoyan scan 192.168.254.20` looks at every port of one device.
- Both work without internet and without a model: an isolated Wi-Fi may have neither.
- "Scan my network and find my other MacBook" works in the chat and through the MCP server, where there is internet.

## Non-goals

- Testing for vulnerabilities, trying passwords, signing in.
- Networks of other people, public addresses, IPv6, and more than 256 addresses.
- Hiding the scan. It makes ordinary connections, which the other device may log.
- Guessing the operating system, and UDP ports, except to ask a device for its name.

## What would make it a failure

- TaoYan contacts a device in a network that is not the owner's, for example in a café that uses the same numbers.
- A website or a model starts a scan that the owner did not ask for.
- A device misbehaves because of the scan, for example a printer prints pages.
- The list says "no other device" when macOS only did not let TaoYan look.

## Approaches

1. **TaoYan tries the connections itself.** No other program and no administrator password. Every address and port
   goes through the scope check. It reads versions only from what a service says by itself. **Recommended.**
2. **Use `nmap`.** It knows more services and guesses the system. But it has to be installed, and it contacts devices
   by itself, outside TaoYan's scope check. It can still be added later for one device.
3. **Only listen to what devices announce (Bonjour).** Quick and harmless, but it misses every service that does not
   announce itself, such as an app under development.

## The permission

```sh
taoyan target add 192.168.254.0/24
```

It asks for a yes, in a terminal, and the question says that **every device** in that network has to be the owner's.
The chat asks the same question when the network is not registered yet. No model sees or answers it.

An entry for a network is stricter than one for a machine: (Call)

| Rule | Why |
|---|---|
| private IPv4 addresses, at most 256 | nothing public, and nothing endless |
| only the network that this computer is connected to right now | not one behind a router or a VPN |
| only while the router is the same, recognised by its hardware address | half the world uses `192.168.1.x`. At another place the entry does not count |
| ends after 7 days | a Wi-Fi changes, and guests join |

Without any router the entry ends the same day. If TaoYan cannot tell which router it is, it refuses and says why.

Changed on 2026-12-25 by the owner: macOS 27.2.1 hides all hardware addresses from Homebrew's Python, even when Python is
allowed to reach local devices, so TaoYan refused every network. It now recognises such a network by the number of its
router, says so in the question, and the entry ends the same day. An entry with a hardware address stays as strict as
before.

While the entry counts, `taoyan recon 192.168.254.20:8000` works for the devices in it too. (Call)

## What a scan does

1. **Find devices.** One ordinary connection attempt to each address. A device that is there has to tell its hardware
   address, also when its firewall keeps silent, and the system remembers that for a moment. TaoYan reads it there.
2. **Ask for names.** One question to each device found, which gives names such as `Marks-MacBook.local`.
3. **Try ports.** About 150 usual ports of each device: remote login, file and screen sharing, web, databases,
   development servers. For one named device all 65,535.
4. **See what answers.** TaoYan reads what a service says first. SSH, mail and many databases name their version. If
   it says nothing, TaoYan asks for a web page, as recon does. It never sends anything to printer ports.

```text
192.168.254.0/24: 3 devices
  192.168.254.254  router               53, 80 web "Home Gateway", 443
  192.168.254.20   Marks-MacBook.local  22 SSH OpenSSH_10.2, 5000 AirPlay (usually), 5900 screen sharing
  192.168.254.174  this Mac             5000 AirPlay (usually), 7000 AirPlay (usually)
```

"Usually" means that the port is known for it, but the service did not say so.

| Limit | Value |
|---|---|
| connections at the same time | 100 for a network, 200 for one device |
| waiting for an answer | 1 second |
| a whole scan | 10 minutes |

Measured on this Mac against itself: all 65,535 ports in 7 seconds. A device whose firewall keeps silent takes up to
6 minutes, because every port has to time out.

## Scope check and log

- Before a device is contacted, the scope check decides about it: no STOP file, the entry counts, the router is the
  same, and the address is in the network. The log gets one record with the address and the ports, before the first
  connection. One record for each port would take longer than the scan.
- Ctrl-C and the STOP file end a scan before the next device, and within a second inside one.
- A scan is saved like a run. `taoyan runs` and `taoyan show` show it.

## Chat, MCP and what goes to a model

- In the chat, "my network" means the registered network that this computer is on. Another address counts only if the
  owner typed it, as today.
- The MCP server gets one more tool, `scan`, and the Claude CLI asks the owner before each one, as for `recon`.
- The model gets names, addresses, ports and what the services said, marked as data. Hardware addresses stay here.
- `taoyan scan` alone uses no model, and its results stay on this computer.

## When something goes wrong

| What happens | What TaoYan says |
|---|---|
| macOS does not let it see the local network | that this is the reason, and where to allow it: System Settings, Privacy & Security, Local Network. Or to use the Terminal app |
| Only the router answers | that the Wi-Fi may keep its devices apart ("client isolation" in the router's settings), or the other device sleeps |
| A device is there, but no port answers | that its firewall may keep silent, so this does not mean that nothing runs |
| The network changed during the scan | that it stopped, and why |

**macOS matters here.** Since macOS 15 a program needs permission to reach local devices. Tools started in the
Terminal app have it. On this Mac, started from VS Code, the system shows TaoYan's Python an empty list of devices,
while the same command from the shell shows seven entries. This probably also affects a recon of a VM at a private
address. It was not tried against another device, because that needs this design to be approved first.

## Where it goes in the code

| Part | Change |
|---|---|
| `scope/network.py` (new), `scope/registry.py`, `scope/gate.py`, `scope/models.py`, `store/db.py` | the entry for a network, and the decision about one device |
| `tools/neighbours.py` (new) | this computer's own network, router and list of devices, from the system |
| `tools/ports.py` (new) | the connections, and what a service says first |
| `cli/scan.py` (new), `cli/target.py`, `cli/show.py` | the command, the question and the result |
| `agents/taoyan/`, `mcp_server.py` | the chat and the tool |

## Tests

Without any other device: services on this computer stand in for the ports, and a made-up list of devices for the
network. They cover a silent firewall, a service that never stops talking, a printer port, the same numbers behind
another router, a changed network, and every row of the table above.

At the end, one real scan. The owner registers the network and starts it.

## Settled while planning

Each of these was left open above, or turned out to matter when the code was read. (Call)

- **A registered machine can be scanned too**, such as `localhost` or a VM: its entry covers every port. The question
  for new entries no longer says "every port that you name".
- **A web page gets 3 seconds to come, and finding a device 2.** Development servers build a page when it is asked
  for, and a question to a whole Wi-Fi is sent again only after a second.
- **A device with an open printer port gets no web request on unusual ports.** Some printers print whatever arrives
  on ports that no list names.
- **If the system does not know the router's hardware address**, TaoYan sends one empty packet to the router, so that
  the system asks for it.
- **Where the computer is, is checked again every second** during a scan, so that a laptop that was closed and opened
  somewhere else does not go on there. A connection also has to leave through that network, and not through a VPN.
- **A router that answers for every address** does not turn them into 254 devices.
- **In the chat, TaoYan asks before a scan** if the owner's last message has no word such as "scan", "network" or
  "Wi-Fi". The choice of a model alone never starts one.
- **Only macOS for now.** Elsewhere TaoYan says that it cannot recognise a network. Machines can still be scanned.

## Build order

1. The entry for a network and its scope check.
2. `taoyan scan`, for a network and for one device.
3. The chat and the MCP tool.

## Known gaps

Found by the final review and not fixed:

- If the program itself fails at one device, that device is shown as "not looked at", but the run has no note about it.
- After a scan of `localhost` is stopped, it still starts on the second address of this computer for a moment.
- If the computer changes its network while devices are looked for, addresses from the new place can be in the list. None of
  them is looked at.
- `taoyan target remove 192.168.254.20` does not say that an entry for the whole network still allows that device.
- If macOS hides the router's hardware address, and this computer is in two networks with the same numbers and the same
  router address, one entry counts for both. The question before registering does not say so.

Decided while fixing the review's findings:

- In the chat, an address that was typed but cannot be scanned (`8.8.8.8`, `192.168.0.0/16`, `Marks-MacBook.local`) is
  answered with the reason. A plain word such as `MacBook` or `myserver` means: look for it in the network.
- A recon refuses printer ports too, except on this computer itself, where monitoring programs use port 9100.
- A port that resets the connection counts as closed, so a service that is overloaded can look closed.

Not tried yet: any other device, the permission of macOS in the Terminal app, Linux.
