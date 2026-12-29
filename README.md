![Quiet Streams](docs/logo.png)

# Quiet Streams for Home Assistant

Your UniFi Protect cameras stream only while someone is watching. The rest of the time the dashboard shows still pictures, and the streams on your UniFi console are closed.

## What it does

- **A camera card.** It shows a picture that refreshes by itself. Tap it to watch live, tap again to close.
- **Opens the stream when you tap, closes it afterwards.** The stream closes about 10 seconds after the last person stops watching, and also when a browser is closed or loses its connection.
- **Cleans up.** Every two minutes it checks for streams it left open, for example because Home Assistant was restarted.
- **Leaves others alone.** Streams that were already open are not touched, unless you ask for that.
- **Shows what is open.** The sensor **Open camera streams** lists the cameras.

Your recordings are not affected. UniFi Protect keeps recording as before.

## What you need

- Home Assistant 2026.12 or newer
- UniFi Protect 7.2.105 or newer
- The [UniFi Protect integration](https://www.home-assistant.io/integrations/unifiprotect/) in Home Assistant, connected with an API key

Quiet Streams uses the connection of the UniFi Protect integration. You enter the API key there, once. Quiet Streams never asks for it and doesn't store it.

## 1. Create a UniFi API key

1. In a browser on your home network, open your UniFi console by its IP address, for example `https://192.168.1.1`. The browser may warn about the certificate, because the console makes its own.
2. Sign in as an administrator.
3. Open **UniFi Protect**, then **Integrations**. The direct address is `https://YOUR-CONSOLE-IP/protect/integrations/`.
4. Type a name for the key, such as `Home Assistant`, and choose **Create API Key**.
5. Copy the key right away and keep it somewhere safe, such as a password manager.

Treat the key like a password. Anyone who has it can use your cameras through the console. Don't post it in a forum or a bug report. If it gets out, delete it on the same page and create a new one.

## 2. Put the key in Home Assistant

**If you don't have the UniFi Protect integration yet**

1. Go to **Settings > Devices & services > Add integration** and choose **UniFi Protect**.
2. Choose how to connect:
   - **API key only** is the simplest and is enough for Quiet Streams.
   - **API key and local user** gives you more switches and sensors. It needs a local user, see below.
3. Under **Host**, enter the IP address of the console. Leave **Port** as it is.
4. Paste the key under **API key**.
5. Leave **Verify SSL certificate** off, unless you put your own certificate on the console. Then choose **Submit**.

**If you already have it**

1. Go to **Settings > Devices & services > UniFi Protect**.
2. Open the three-dot menu and choose **Reconfigure**.
3. Choose the way you connect now, paste the new key under **API key**, and choose **Submit**. With a local user you can leave the password empty to keep it.

**Making a local user** (only for **API key and local user**)

1. On the console, open **Admins & Users**, then the **Admins** tab.
2. Choose **+**, then **Add Admin**.
3. Turn on **Restrict to local access only** and enter a username and password.
4. For Protect, choose **Full Management**, then **Add**.

A Ubiquiti cloud account (the one for unifi.ui.com) does not work here.

**Check it:** open one of your cameras in Home Assistant. If you see a picture, the key works.

## 3. Install Quiet Streams

**With the Marketplace** (HACS, now built into Home Assistant)

1. Go to **Settings > Marketplace** and choose **Add from link**.
2. Paste `https://github.com/aclure/ha-quiet-streams` and choose **Add**.
3. Open **Quiet Streams** in the list and choose **Install**.
4. Choose **Restart Home Assistant**.

**By hand:** copy the folder `custom_components/quiet_streams` into the `custom_components` folder next to your `configuration.yaml`, then restart Home Assistant.

**Then add it:** go to **Settings > Devices & services > Add integration** and choose **Quiet Streams**. Reload the browser page afterwards, so that the card is found.

## 4. Choose the options

![The options](docs/options.jpg)

| Option | What it does |
|---|---|
| **Cameras to keep open** | These always stream. Use it for a camera that something in Home Assistant needs all the time. |
| **Hide the repair notes about closed streams** | UniFi Protect reports every camera without an open stream as a problem. Here that is on purpose, so the notes are hidden. Don't press **Fix** on them: that opens the stream for good. |
| **Also close streams that something else opened** | Off at first. See the warning below. |

You can change them later with the gear icon at **Settings > Devices & services > Quiet Streams**.

> **Warning:** don't turn on **Also close streams that something else opened** if another program uses your camera streams, such as Frigate, Scrypted, HomeKit or a video wall. It would lose its picture.

Were your streams open before you installed this? Then they stay open. To close them, turn that option on, or switch off RTSPS for each camera in UniFi Protect.

## 5. Add the card

Edit a dashboard, choose **Add card**, and look for **Quiet camera**. Choose the camera and save.

Or in YAML:

```yaml
type: custom:quiet-camera-card
entity: camera.front_door
name: Front door
quality: medium
refresh: 10
aspect_ratio: "16:9"
```

| Setting | Default | |
|---|---|---|
| `entity` | | The camera. Other brands work too, with Home Assistant's own live view. |
| `name` | the camera's name | Use `""` for no name. |
| `quality` | `medium` | `high`, `medium` or `low`, for the live view. |
| `refresh` | `10` | Seconds between two pictures. |
| `aspect_ratio` | `16:9` | The shape of the card. |

Use this card in place of other live camera cards. A card that always shows live video needs a stream that is always open.

At home the live view connects directly, with little delay. If that doesn't work, for example when you are away, the card uses Home Assistant's own player, which is a few seconds behind.

## For automations

The action **Quiet Streams: Open a stream** opens a camera for some minutes, for example before you record a clip:

```yaml
actions:
  - action: quiet_streams.open
    data:
      entity_id: camera.front_door
      minutes: 2
  - action: camera.record
    target:
      entity_id: camera.front_door
    data:
      filename: /media/front_door.mp4
      duration: 30
```

Snapshots (`camera.snapshot`) don't need a stream.

## If something doesn't work

| What you see | What to do |
|---|---|
| "Set up the UniFi Protect integration first" | Do steps 1 and 2 above. |
| "UniFi Protect is not ready, or has no API key" | Add the key with **Reconfigure** (step 2). If you did, wait a minute after a restart. |
| "Custom element doesn't exist: quiet-camera-card" | Reload the page. In the phone app, close the app and open it again. This can also happen when a page was opened while Home Assistant was still starting. |
| The card shows "No picture" | Check that the camera is online in UniFi Protect. |
| The live view always takes a few seconds | The direct connection doesn't work. Check that the browser can reach Home Assistant on port 18555. |
| Another program lost its cameras | Turn off **Also close streams that something else opened**, then open the streams again in that program or in UniFi Protect. |

## Removing it

Delete **Quiet Streams** at **Settings > Devices & services**. It closes the streams it opened. Then remove it in the Marketplace and take the cards off your dashboards.

You can delete the API key on the same UniFi page where you made it, but only if you no longer use the UniFi Protect integration.

---

Not made or supported by Ubiquiti. UniFi and UniFi Protect are trademarks of Ubiquiti Inc.
