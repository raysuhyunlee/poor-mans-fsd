#!/usr/bin/env python3
"""Download or upload the C2 (EON) boot logo stored in the splash partition.

  python3 scripts/logo.py download <ip> [-o logo.png]
  python3 scripts/logo.py upload <ip> logo.png

Images on the PC are landscape 1920x1080. The device stores them portrait
(1080x1920, raw BGR after a 512-byte "SPLASH!!" header).

The partition holds several images 12 MiB apart. The bootloader picks one of
the "booting" slots depending on how the device powered on (cold boot vs
reboot), so upload writes every booting slot; recovery/fastboot are left alone.
"""
import argparse
import hashlib
import struct
import subprocess
import sys
import time

from PIL import Image

HOST = "comma"  # ~/.ssh/config entry written by scripts/setup_ssh.py
PARTITION = "/dev/block/bootdevice/by-name/splash"
HEADER_SIZE = 512
DEV_W, DEV_H = 1080, 1920
PC_W, PC_H = 1920, 1080
DATA_SIZE = HEADER_SIZE + DEV_W * DEV_H * 3
SLOT_STRIDE = 12 * 1024 * 1024
BOOT_SLOTS = (0, 1, 2, 4)  # 3: recovery, 5: fastboot, 6: LeEco warning


def ssh(args, cmd, data=None):
  ssh_cmd = ["ssh", "-o", f"HostName={args.ip}",
             "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new",
             HOST, cmd]
  r = subprocess.run(ssh_cmd, input=data, capture_output=True)
  if r.returncode != 0:
    sys.exit(f"ssh failed: {r.stderr.decode().strip()}")
  return r.stdout


def skip_blocks(slot):
  return slot * SLOT_STRIDE // HEADER_SIZE


def read_splash(args, slot=0):
  data = ssh(args, f"dd if={PARTITION} bs={HEADER_SIZE} skip={skip_blocks(slot)} "
                   f"count={DATA_SIZE // HEADER_SIZE} 2>/dev/null")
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

  stamp = time.strftime('%Y%m%d-%H%M%S')
  pending = {}
  for slot in BOOT_SLOTS:
    current = read_splash(args, slot)
    new = current[:HEADER_SIZE] + pixels
    if new == current:
      continue
    backup = f"splash_backup_{args.ip}_{stamp}_slot{slot}.img"
    with open(backup, "wb") as f:
      f.write(current)
    print(f"backup of slot {slot}: {backup}")
    pending[slot] = (new, backup)

  if not pending:
    print("logo is already identical, nothing to do")
    return

  if not args.yes and input(f"write {args.image} to slots {sorted(pending)} on {args.ip}? [y/N] ").strip().lower() != "y":
    sys.exit("aborted")

  for slot, (new, _) in pending.items():
    ssh(args, f"dd of={PARTITION} bs={HEADER_SIZE} seek={skip_blocks(slot)} conv=notrunc,fsync 2>/dev/null", data=new)

  # drop the page cache so the verify reads back from flash
  ssh(args, "sync; echo 3 > /proc/sys/vm/drop_caches")
  failed = [slot for slot, (new, _) in pending.items()
            if hashlib.sha256(read_splash(args, slot)).digest() != hashlib.sha256(new).digest()]
  if failed:
    restore = "\n".join(f"  ssh -o HostName={args.ip} {HOST} 'dd of={PARTITION} bs={HEADER_SIZE} "
                        f"seek={skip_blocks(slot)} conv=notrunc,fsync' < {pending[slot][1]}" for slot in failed)
    sys.exit(f"verify failed for slots {failed}! restore the backups with:\n{restore}")
  print(f"uploaded and verified slots {sorted(pending)}. reboot the device to see the new logo.")


def main():
  p = argparse.ArgumentParser(description="C2 boot logo download/upload")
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
