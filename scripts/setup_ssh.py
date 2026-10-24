#!/usr/bin/env python3
"""One-time SSH setup for reaching the C2 (EON) from this machine.

  python3 scripts/setup_ssh.py <key_name>

Writes a "Host comma" entry using ~/.ssh/<key_name> to ~/.ssh/config without
a HostName, so the other scripts pass the device IP on every run.
The public key must be registered on your GitHub account, and your GitHub
username added on the device under Settings > Network > SSH Keys.
"""
import argparse
import os
import shutil
import sys
import time

HOST = "comma"
SSH_DIR = os.path.expanduser("~/.ssh")
CONFIG = os.path.join(SSH_DIR, "config")


def host_block(key):
  return (f"Host {HOST}\n"
          "  User root\n"
          "  Port 8022\n"
          f"  IdentityFile {key}\n"
          "  IdentitiesOnly yes\n"
          f"  HostKeyAlias {HOST}\n"
          "  PubkeyAcceptedAlgorithms +ssh-rsa\n"
          "  HostKeyAlgorithms +ssh-rsa\n")


def write_config(key):
  lines = open(CONFIG).read().splitlines(keepends=True) if os.path.exists(CONFIG) else []

  # drop the existing "Host comma" block (up to the next Host/Match line)
  out, skip = [], False
  for line in lines:
    words = line.split()
    if words and words[0].lower() in ("host", "match"):
      skip = words[0].lower() == "host" and words[1:] == [HOST]
    if not skip:
      out.append(line)

  if os.path.exists(CONFIG):
    shutil.copy(CONFIG, f"{CONFIG}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
  rest = "".join(out).lstrip("\n")
  with open(CONFIG, "w") as f:
    f.write(host_block(key) + ("\n" + rest if rest else ""))
  os.chmod(CONFIG, 0o600)
  print(f"wrote 'Host {HOST}' to {CONFIG}")


def main():
  p = argparse.ArgumentParser(description="one-time SSH setup for the C2")
  p.add_argument("key_name", help="private key file name in ~/.ssh (e.g. id_ed25519)")
  args = p.parse_args()

  key = os.path.join(SSH_DIR, args.key_name)
  if not os.path.isfile(key):
    sys.exit(f"{key} not found")
  write_config(key.replace(os.path.expanduser("~"), "~", 1))

  print("\nnext: register the public key on GitHub, then on the device add your GitHub\n"
        "username under Settings > Network > SSH Keys\n"
        f"test with: ssh -o HostName=<ip> {HOST}")


if __name__ == "__main__":
  main()
