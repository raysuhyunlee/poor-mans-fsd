#!/usr/bin/env python3
"""Install or update this repo on a C2 (EON) at /data/openpilot.

  python3 scripts/deploy.py install <ip> [--branch main]
  python3 scripts/deploy.py update <ip> [--branch main]

install clones into /data/openpilot_new first and swaps it in only after the
clone succeeds, so a failed download leaves the current install untouched.
update discards local changes on the device and resets to the remote branch.
"""
import argparse
import os
import subprocess
import sys

REPO = "https://github.com/raysuhyunlee/poor-mans-fsd.git"


def ssh(args, cmd):
  ssh_cmd = ["ssh", "-i", os.path.expanduser(args.key), "-p", str(args.port),
             "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new",
             f"root@{args.ip}", cmd]
  if subprocess.run(ssh_cmd).returncode != 0:
    sys.exit("remote command failed")


def reboot_cmd(args):
  return "" if args.no_reboot else " && echo rebooting... && reboot"


def install(args):
  print(f"installing {REPO} ({args.branch}) on {args.ip}")
  ssh(args, "set -e; cd /data; rm -rf openpilot_new; "
            f"git clone --depth 1 -b {args.branch} {REPO} openpilot_new; "
            "rm -rf openpilot; mv openpilot_new openpilot; echo installed" + reboot_cmd(args))


def update(args):
  print(f"updating {args.ip} to origin/{args.branch}")
  ssh(args, f"set -e; cd /data/openpilot; git fetch --depth 1 origin {args.branch}; "
            "git reset --hard FETCH_HEAD; git log -1 --oneline" + reboot_cmd(args))


def main():
  p = argparse.ArgumentParser(description="C2 openpilot install/update")
  p.add_argument("--key", default="~/.ssh/openpilot_rsa", help="ssh private key")
  p.add_argument("--port", type=int, default=8022)
  sub = p.add_subparsers(dest="command", required=True)

  i = sub.add_parser("install", help="replace /data/openpilot with a fresh clone")
  i.set_defaults(func=install)

  u = sub.add_parser("update", help="pull the latest branch into /data/openpilot")
  u.set_defaults(func=update)

  for s in (i, u):
    s.add_argument("ip")
    s.add_argument("--branch", default="main")
    s.add_argument("--no-reboot", action="store_true")

  args = p.parse_args()
  args.func(args)


if __name__ == "__main__":
  main()
