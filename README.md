# CoreELEC for Home Assistant

Shows how a CoreELEC box is doing, as sensors in Home Assistant: CPU, GPU, memory, storage, network, temperature, services and uptime. It reads the box over SSH once a minute and installs nothing on it.

## Boxes

Any box that runs CoreELEC. It was developed with a Ugoos AM9 Pro on CoreELEC 22.

- **Other Ugoos boxes:** CoreELEC also supports the AM6, AM6B, AM7, AM8, AM8 Pro, AM9, SK1, SK4, X3 Pro, X4 and X5M Pro. They are untested.
- **LibreELEC** is accepted too, and also untested.
- **Android:** a box that still runs its original Android cannot be read.

## Before you start

On the box, open the CoreELEC settings and go to **Services**:

- Turn on **Enable SSH**.
- Set your own **SSH Password**. The default one is widely known.
- Leave **Disable SSH Password** off, because the integration logs in with the password.

## Install

You need Home Assistant 2026.10.4 or newer.

[![Open this repository in your Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=chodeus&repository=ha-coreelec&category=integration)

1. Use the button, or open the **Marketplace**, choose **Add from link** and paste `https://github.com/chodeus/ha-coreelec`. In an older version with HACS, that is **Custom repositories**, with the type **Integration**.
2. Install **CoreELEC**.
3. Restart Home Assistant.

## Connect a box

Home Assistant finds the box by itself. Go to **Settings > Devices & services**, choose **Add** on the CoreELEC box that was discovered, and enter its SSH password. CoreELEC's default password is already filled in.

If the box is not offered, choose **Add integration**, then **CoreELEC**, and enter its IP address. A box where SSH was off is offered after its next restart.

## Sensors

| Sensor | What it shows |
| --- | --- |
| CPU usage | Average since the last reading |
| GPU usage | At the moment of the reading; only if the box reports it |
| Memory usage | Memory in use |
| Swap usage | Only on a box with swap |
| Storage usage | How full `/storage` is |
| Load (1, 5 and 15 min) | The system load |
| Network in, Network out | Average speed since the last reading, cable and Wi-Fi together |
| Temperature | The hottest sensor of the chip |
| Running services, Failed services | Number of system services |
| Uptime | When the box was started |
| System version | The installed CoreELEC version |

CPU usage and network speed are unknown for the first minute, because they need two readings.

## Good to know

- The integration logs in as `root`, the user CoreELEC has for SSH. It only runs one fixed command, which reads and changes nothing.
- It works inside your home network. Home Assistant connects straight to the box, so nothing has to be reachable from the internet: do not forward the SSH port of the box on your router.
- The connection is encrypted, and the saved password is only sent to a device with the SSH host key of the box.
- Home Assistant stores the password as readable text in its own configuration, as it does for other integrations.
- When the password on the box was changed, Home Assistant asks for the new one. When the box has a new SSH host key, it warns you before the password is sent.
