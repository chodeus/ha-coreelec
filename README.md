# CoreELEC for Home Assistant

Shows in Home Assistant what a CoreELEC box plays and how it is doing, controls it, shows your messages on its screen, and tells you about new versions of CoreELEC and of add-ons: a media player, the keys of a remote, a keyboard, and sensors for the picture and sound format, CPU, GPU, memory, storage, network, temperature, services and uptime. It works over SSH and installs nothing on the box.

This is an unofficial custom integration. It is not made, supported or endorsed by CoreELEC, Ugoos, Kodi or Home Assistant. Kodi® is a registered trademark of the XBMC Foundation.

## Boxes

Any box that runs CoreELEC. It is tested on a Ugoos AM9 Pro with CoreELEC 22.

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

## Player

The player shows what Kodi plays: the title with its series, season and episode, or with its artist and album, the poster or album cover, and the position. It follows what you do in Kodi at once, not once a minute like most sensors. When Kodi was off, it can take a minute.

- **Any add-on or skin** can start the film, as long as Kodi itself plays it. When an add-on gives Kodi no title, the player shows the name of the file.
- **The poster** is the copy that Kodi keeps of it, or comes from the address that the add-on gave Kodi, such as your Plex server. Home Assistant must be able to reach that address. What starts from a plain list of files often has no poster.
- **Theme music** in the menus of PM4K, and of players made from it, does not count as playing, but stop and pause silence it. From any other add-on it counts as music.
- **Controls:** play, pause, stop, next, previous, the position, volume up and down, and mute. Whether next and previous change the chapter, the episode or the track depends on what plays. While the menus cover a film, they cannot change the chapter: previous then starts the film again.
- **Volume and mute** go to the TV or sound system if Kodi controls it over HDMI (CEC), and otherwise to Kodi itself. Kodi can neither change the volume of passthrough sound nor mute it.
- **If the TV or sound system takes the mute,** the player shows what Kodi believes, and that can be the opposite: Kodi can miss a mute with their own remote, and a sound system can tell Kodi 22 at its start that it is muted when it is not. To correct it, press mute once on the remote of the TV or sound system. A mute with the remote of the box can show a minute late.
- **Sound system:** if Home Assistant has a media player for your TV or sound system, the player of the box can use its mute instead of what Kodi believes. Go to **Settings > Devices & services > CoreELEC**, choose the gear icon next to the box and choose that media player as **Sound system**. While it says whether it is muted, which most do while the device is on, the player of the box shows the mute of that device, and a mute that Kodi made itself while Home Assistant was connected to it. A mute from Home Assistant still goes through Kodi, and the player of the box shows it without waiting for that media player. Only if Kodi believes that the sound is like that already, and so would do nothing, the device gets it directly. If that media player does not show the mute within about 20 seconds, the player of the box goes back to what that media player shows. While that media player does not say, and for volume up and down, everything works as without this setting. A mute that Kodi made itself while Home Assistant was not connected to it does not show; the mute key on the remote of the box ends it.
- **Off** usually means that Kodi does not run, or that **Allow remote control from applications on this system** is off. Kodi has it on by default, in its settings under **Services > Control**.

## Sensors

| Sensor | What it shows |
| --- | --- |
| Now playing | What Kodi plays, such as `Example Series S1E2: The Door`. It is unknown for pictures |
| Video format | Its picture, such as `4K HEVC Dolby Vision profile 7 FEL` |
| Audio format | Its sound, such as `Dolby TrueHD Atmos 7.1, passthrough` |
| Screensaver | On while Kodi shows its screensaver |
| CPU usage | Average since the last reading |
| GPU usage | At the moment of the reading |
| Memory usage | Memory in use |
| Swap usage | Swap space in use |
| Storage usage | How full `/storage` is |
| Load (1, 5 and 15 min) | The system load |
| Network in, Network out | Average speed since the last reading, cable and Wi-Fi together |
| Network cable speed | The speed that the box and the router or switch agreed on |
| Temperature | The hottest sensor of the chip |
| Picture output | The resolution and refresh rate sent to the TV, such as `2160p60hz` |
| HDR type | What is sent to the TV: SDR, HDR10, HDR10+, HLG or Dolby Vision |
| Color format, Color depth | The colors sent to the TV, such as YCbCr 4:2:2 with 10 bit. While HDR type is Dolby Vision, RGB with 8 bit is normal: the 12-bit picture of Dolby Vision travels inside it |
| Internal storage life used | Built-in storage (eMMC) wears out a little with every write. This is the chip's own estimate, in steps of 10: 10 means up to 10 %, and 110 more than its whole rated life |
| Running services, Failed services | Number of system services. Failed services also has their names, as an attribute |
| Last Kodi crash | When Kodi last crashed, if it ever did |
| Uptime | When the box was started |
| System version | The installed CoreELEC version |
| Add-on updates | How many add-ons wait for an update in Kodi, see [Update notices](#update-notices) |

Now playing, Video format and Audio format change together with the player, and Screensaver follows Kodi at once too. It stays off if no screensaver is chosen in Kodi's settings. Home Assistant lists the names from Now playing under **Activity**: disable the sensor if you do not want that. Only Kodi 22 tells the Dolby Vision profile, Atmos and DTS:X. HDR type can differ from the video format, for example when the TV does not support Dolby Vision.

Home Assistant reads the other sensors once a minute. CPU usage and network speed need two readings, so after the first one, and after a restart of the box, the next one follows within seconds.

The other sensors appear once the box has given a value for them. A box that has never had swap or a network cable gets no sensor for it. Swap usage, Load (5 min), Load (15 min), Network cable speed and Running services start disabled, as few people need them: enable one in its settings. Color depth is only known on boxes with a newer chip, such as the S905X5: the HDMI driver of older chips counts it in another way.

## Messages on the screen

The box is also a notify entity. The action **Send a notification message** (`notify.send_message`) with it shows your message in a corner of Kodi's screen for a few seconds, over a film too. It stands on one line of at most 300 characters. Kodi's own skin shows a long one until all of it has scrolled by, another skin may cut it off. Without a title, the message gets the title Home Assistant. Kodi draws its screensaver over the message, so you can miss one while Screensaver is on.

## Update notices

A notice tells you when there is a newer version, with its release notes. Home Assistant also lists it under **Settings > System > Updates**. Nothing is installed from there: you update the box itself, as before.

Home Assistant looks at the GitHub pages below when it starts, twice a day after that, and when you choose **Check for updates** on the page **Updates**.

**System update** is for CoreELEC itself. A build names the GitHub page that it was made from, so this works for an official and for a custom build. The notice appears once that page has a release for your type of box. The **System version** sensor shows what is installed, and so does the line **Firmware** on the page of the box.

**Add-ons from a zip file**, such as a Plex player: Home Assistant looks for their GitHub page itself. It tries the page that the add-on names, then the copies (forks) of that page and the projects that have the ID of the add-on as their name. A page counts only if it has a release with the version on your box. With a newer version that is on no page, such as a test build, the notices go on with the page that was found before. With many such add-ons, the first search can take a few hours.

When it has found the page, the add-on gets its own entity on the page of the box, such as **Example Player update**. Look whose page it is before you install a file from it: anyone can give a project the ID of an add-on as its name.

If an add-on gets no entity, enter its page once:

1. Go to **Settings > Devices & services > CoreELEC** and choose **Add Kodi add-on**.
2. Paste the address of the page that the zip file came from, such as `https://github.com/owner/project`.

Both ways need releases with a zip file that has the ID and the version of the add-on in its name, such as `script.example-1.2.3.zip`. Without the version in its name, the tag of the release must be the version, such as `v1.2.3`. This does not work for a repository add-on, such as `repository.example`.

A page that you enter replaces the one that was found. If you install another add-on from it later, and that one gets no entity, add the page again. To take a page away, open the menu with the three dots next to it on the page of the integration and choose **Delete**; Home Assistant then looks for a page itself again. To stop a notice, disable its entity.

**Add-ons from a Kodi repository** need nothing, because Kodi looks for their updates itself, and installs them unless you changed that. If you set **Updates** to **Notify, but don't install updates** in Kodi's settings, under **System > Add-ons**, the sensor **Add-on updates** shows how many wait.

**Pre-releases** count only if the box runs one that is on that page, or if the page has no normal release of your version or a newer one.

## Buttons

| Button | What it does |
| --- | --- |
| Up, Down, Left, Right, OK, Back | Like the keys of a remote: they move through the menus, and during a film OK shows Kodi's controls. |
| Home | Opens Kodi's home screen. A film goes on. |
| Menu | Opens the menu for what is selected. During a film, it shows Kodi's controls. |
| Info | Shows details about what is selected, or about the film. |
| Restart Kodi | Restarts only Kodi. Whatever is playing stops. |
| Reboot | Restarts the whole box. |

When a screensaver is on, the first key only ends it.

**A held key** does what a long press on a real remote does. Hold it on the [remote card](#remote-dashboard), or use the action **Hold key** (`coreelec.hold_key`) with its button in an automation:

| Held key | In the menus | During a film in full screen |
| --- | --- | --- |
| OK | Opens the menu for what is selected | Pauses it, or goes on |
| Back | Opens the home screen | Stops it |
| Up | Like a press | Switches to the next sound track |
| Down | Like a press | Switches to the next subtitles, or turns them off |
| Menu | Opens the options beside a list | Like a press |

- **Music in full screen:** OK and Back do the same as during a film, and Left and Right rewind and fast-forward.
- **Live TV and radio:** OK opens the list of channels instead.
- **PM4K, and players made from it,** show a film in a window of their own, and decide themselves what a held key does there.
- Where Kodi has nothing else for a held key, it acts like a press.
- **On the card,** an arrow key goes on until you let it go: each of them in the menus, and Left and Right also during a film. In the menu of a disc, Up and Down move one step. The keys for louder and quieter go on too. In Safari before version 13, a finger or the mouse can press a key but not hold it.

There is no button that switches the box off, because the integration could not switch it on again.

## Keyboard

The field **Keyboard** types a text into Kodi, such as the name of a film. First open the search on the box. Then type the text into the field in Home Assistant and press Enter.

- **It works** with Kodi's own keyboard, with a text box that is selected, and with the search of PM4K and of players made from it.
- **Letters that another add-on draws itself** may take no text. Home Assistant then shows an error. Only in Kodi's settings it cannot tell: look at the screen there.
- **In PM4K, and players made from it,** press Right afterwards for the results. Back does nothing while the text box is selected: press Down first.
- **Do not type passwords.** Home Assistant keeps every action in its own database, with the text, for 10 days unless you changed that.

## Remote dashboard

The integration can add a page to the sidebar with the remote, the keyboard and the player. It is off at first. To turn it on, go to **Settings > Devices & services > CoreELEC**, choose the gear icon next to the box and turn on **Remote dashboard**. Every user of your Home Assistant can open the page.

The remote is also a card for a dashboard of your own: choose **Edit dashboard**, **Add card** and **By card** there, and search for **CoreELEC remote**. In YAML, with the entity ID of your player, or of one of the keys if you disabled the player:

```yaml
type: custom:coreelec-remote
entity: media_player.coreelec
```

- **Grey keys** mean that Home Assistant has no connection to Kodi. Usually Kodi or the box is off; [Player](#player) names another reason. The page then also has the button **Restart Kodi**.
- **The mute key** is colored while the player shows the sound as muted. [Player](#player) tells what it can mute, and what to do when that is wrong.
- **To leave a key out**, disable its entity. On the page this also works for the keyboard, the formats, **Restart Kodi**, and the player with the volume keys.
- If a dashboard says that `coreelec-remote` does not exist, reload the page.

## Good to know

- The integration logs in as `root`, the user CoreELEC has for SSH. It reads the box with two fixed commands, asks Kodi what it plays, whether it is muted or shows its screensaver, which add-ons it has, what it does with their updates and, when you hold an arrow key or type a text, what is open and selected on its screen and what a text box there contains, and fetches Kodi's copy of the poster; none of this changes anything. Only the controls of the player, the buttons, the keyboard and your messages do, when you use them.
- For the update notices, Home Assistant asks GitHub about the projects that your system and your add-ons from a zip file name, and searches there for the IDs of these add-ons. Nothing else about the box is sent.
- It works inside your home network. Home Assistant connects straight to the box, so nothing has to be reachable from the internet: do not forward the SSH port of the box on your router.
- The connection is encrypted, and the saved password is only sent to a device with the SSH host key of the box.
- Home Assistant stores the password as readable text in its own configuration, as it does for other integrations.
- When the password on the box was changed, Home Assistant asks for the new one. When the box has a new SSH host key, it warns you before the password is sent.

## Report a problem

Open an [issue](https://github.com/chodeus/ha-coreelec/issues) and add the diagnostics file. To get it, go to **Settings > Devices & services > CoreELEC**, open the menu with the three dots next to the box and choose **Download diagnostics**. If Home Assistant has not reached the box since it started, this choice is missing: add the message that it shows next to the box instead.

- **In the file:** the model, the CoreELEC version and the GitHub page that it names, the last value of each sensor that reads the box, whether Kodi is connected and plays, with the picture and sound format, and your add-ons from a zip file with their versions, their GitHub pages and the newest version there.
- **Left out:** the names of what you play, your login, the SSH key of the box and its network addresses.
- **Added by Home Assistant**, as in the file of every integration: facts about itself, such as its version, your time zone and a list of your custom integrations.
