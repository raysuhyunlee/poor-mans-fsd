#!/usr/bin/env python3
"""Download or upload the C2 (EON) boot logo stored in the splash partition.

  python3 scripts/c2_logo.py download <ip> [-o logo.png]
  python3 scripts/c2_logo.py upload <ip> logo.png

Images on the PC are landscape 1920x1080. The device stores them portrait
(1080x1920, raw BGR after a 512-byte "SPLASH!!" header).
"""
import argparse
import hashlib
import os
import struct
import subprocess
import sys
import time

from PIL import Image

PARTITION = "/dev/block/bootdevice/by-name/splash"
HEADER_SIZE = 512
DEV_W, DEV_H = 1080, 1920
PC_W, PC_H = 1920, 1080
DATA_SIZE = HEADER_SIZE + DEV_W * DEV_H * 3


def ssh(args, cmd, data=None):
  ssh_cmd = ["ssh", "-i", os.path.expanduser(args.key), "-p", str(args.port),
             "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new",
             f"root@{args.ip}", cmd]
  r = subprocess.run(ssh_cmd, input=data, capture_output=True)
  if r.returncode != 0:
    sys.exit(f"ssh failed: {r.stderr.decode().strip()}")
  return r.stdout


def read_splash(args):
  data = ssh(args, f"dd if={PARTITION} bs={HEADER_SIZE} count={DATA_SIZE // HEADER_SIZE} 2>/dev/null")
  if len(data) != DATA_SIZE:
    sys.exit(f"unexpected read size: {len(data)} bytes (expected {DATA_SIZE})")
  check_header(data[:HEADER_SIZE])
  return data


def check_header(header):
  magic, w, h = header[:8], *struct.unpack("<II", header[8:16])
  if magic != b"SPLASH!!" or (w, h) != (DEV_W, DEV_H) or any(header[16:]):
    sys.exit(f"unsupported splash header: magic={magic!r} size={w}x{h}")


def download(args):
  data = read_splash(args)
  img = Image.frombytes("RGB", (DEV_W, DEV_H), data[HEADER_SIZE:], "raw", "BGR")
  img.rotate(90, expand=True).save(args.output)  # counter-clockwise
  print(f"saved {args.output} ({PC_W}x{PC_H})")


def upload(args):
  img = Image.open(args.image)
  if img.size != (PC_W, PC_H):
    sys.exit(f"image must be exactly {PC_W}x{PC_H}, got {img.size[0]}x{img.size[1]}")
  if img.mode in ("RGBA", "LA", "P"):
    img = img.convert("RGBA")
    bg = Image.new("RGBA", img.size, (0, 0, 0, 255))
    img = Image.alpha_composite(bg, img)
  img = img.convert("RGB").rotate(-90, expand=True)  # clockwise
  pixels = img.tobytes("raw", "BGR")

  current = read_splash(args)
  new = current[:HEADER_SIZE] + pixels
  if new == current:
    print("logo is already identical, nothing to do")
    return

  backup = f"splash_backup_{args.ip}_{time.strftime('%Y%m%d-%H%M%S')}.img"
  with open(backup, "wb") as f:
    f.write(current)
  print(f"backup of current logo: {backup}")

  if not args.yes and input(f"write {args.image} to {args.ip}? [y/N] ").strip().lower() != "y":
    sys.exit("aborted")

  ssh(args, f"dd of={PARTITION} bs={HEADER_SIZE} conv=notrunc,fsync 2>/dev/null", data=new)
  if hashlib.sha256(read_splash(args)).digest() != hashlib.sha256(new).digest():
    sys.exit(f"verify failed! restore the backup with:\n"
             f"  ssh -i {args.key} -p {args.port} root@{args.ip} 'dd of={PARTITION} bs={HEADER_SIZE} conv=notrunc,fsync' < {backup}")
  print("uploaded and verified. reboot the device to see the new logo.")


def main():
  p = argparse.ArgumentParser(description="C2 boot logo download/upload")
  p.add_argument("--key", default="~/.ssh/openpilot_rsa", help="ssh private key")
  p.add_argument("--port", type=int, default=8022)
  sub = p.add_subparsers(dest="command", required=True)

  d = sub.add_parser("download", help="save the current logo as a 1920x1080 PNG")
  d.add_argument("ip")
  d.add_argument("-o", "--output", default="c2_logo.png")
  d.set_defaults(func=download)

  u = sub.add_parser("upload", help="write a 1920x1080 image as the boot logo")
  u.add_argument("ip")
  u.add_argument("image")
  u.add_argument("-y", "--yes", action="store_true", help="skip the confirmation prompt")
  u.set_defaults(func=upload)

  args = p.parse_args()
  args.func(args)


if __name__ == "__main__":
  main()
