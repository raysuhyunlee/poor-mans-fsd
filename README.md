# Poor Man's FSD

Forked from [APILOT](https://github.com/ajouatom/openpilot/tree/apilot-c2)

## Installation

Connect your PC and the C2 to the same network, then run with the C2's IP address.

```bash
# First install (replaces the existing openpilot and reboots)
python3 scripts/deploy.py install <IP>

# Update (syncs to the latest main branch and reboots)
python3 scripts/deploy.py update <IP>
```

The first boot takes a while because the code is built on the device. The SSH key defaults to `~/.ssh/openpilot_rsa`.

## Changing the Boot Logo

```bash
# Download the current boot logo as a 1920x1080 PNG
python3 scripts/logo.py download <IP> -o logo.png

# Upload a 1920x1080 image as the boot logo (the current logo is backed up automatically)
python3 scripts/logo.py upload <IP> logo.png
```

Reboot after uploading to see the new logo.
