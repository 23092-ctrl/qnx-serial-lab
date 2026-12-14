"""Starts and stops the QNX 8.0 VM with the lab's serial ports, and runs commands on it.

The image is the one `mkqnximage --type=qemu` makes (output/ifs.bin and output/disk-qemu*).
ser2 is QEMU's second -serial (COM2). ser3 and ser4 are extra isa-serial devices at 0x3E8/IRQ 5
and 0x2E8/IRQ 7; the image's devc-ser8250 does not probe them, so a second devc-ser8250 is
started for them over ssh once the VM is up.
"""
import os
import shlex
import subprocess
import time

from .lab import PORTS

SSH_OPTS = ["-o", "LogLevel=ERROR", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null"]


def state_dir(lab):
    """The VM's pid file and console log live with the image: one VM per image, whichever
    lab file (in whichever directory) started it."""
    d = os.path.join(lab.image, ".qsl")
    os.makedirs(d, exist_ok=True)
    return d


def control_path(lab):
    """The socket `qsl inject` talks to while this lab runs."""
    d = os.path.join(os.path.dirname(os.path.abspath(lab.path)), ".qsl")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, os.path.splitext(os.path.basename(lab.path))[0] + ".sock")


def pidfile(lab):
    return os.path.join(state_dir(lab), "qemu.pid")


def running(lab):
    try:
        pid = int(open(pidfile(lab)).read())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError):
        return None


def qemu_command(lab):
    out = os.path.join(lab.image, "output")
    disk = next((os.path.join(out, d) for d in ("disk-qemu.vmdk", "disk-qemu") if os.path.exists(os.path.join(out, d))), None)
    if not os.path.exists(os.path.join(out, "ifs.bin")) or not disk:
        raise RuntimeError(f"no QNX image in {lab.image}: run mkqnximage --type=qemu there first")
    accel = ["-enable-kvm", "-cpu", "host"] if os.access("/dev/kvm", os.W_OK) else ["-cpu", "max"]
    cmd = ["qemu-system-x86_64", *accel, "-smp", "2", "-m", lab.memory,
           "-kernel", os.path.join(out, "ifs.bin"),
           "-drive", f"file={disk},if=ide,id=drv0",
           "-netdev", f"user,id=net0,hostfwd=tcp:127.0.0.1:{lab.ssh_port}-:22",
           "-device", "virtio-net-pci,netdev=net0",
           "-display", "none",
           "-serial", "file:" + os.path.join(state_dir(lab), "console.log")]
    # All three ports are always there, so one running VM serves every lab.
    cmd += ["-serial", f"tcp:127.0.0.1:{lab.tcp_port('ser2')},server=on,wait=off"]
    for name in ("ser3", "ser4"):
        p = PORTS[name]
        cmd += ["-chardev", f"socket,id={name},host=127.0.0.1,port={lab.tcp_port(name)},server=on,wait=off",
                "-device", f"isa-serial,chardev={name},iobase={p['iobase']:#x},irq={p['irq']}"]
    cmd += ["-pidfile", pidfile(lab), "-daemonize"]
    return cmd


def ssh(lab, command, timeout=60, capture=True):
    return subprocess.run(["ssh", *SSH_OPTS, "-o", "BatchMode=yes", "-p", str(lab.ssh_port), "root@127.0.0.1", command],
                          capture_output=capture, text=True, timeout=timeout)


def wait_ssh(lab, timeout=180):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if ssh(lab, "true", timeout=5).returncode == 0:
                return
        except subprocess.TimeoutExpired:
            pass
        time.sleep(2)
    raise RuntimeError(f"QNX did not answer ssh on port {lab.ssh_port} within {timeout} s")


def start_drivers(lab):
    """Starts devc-ser8250 for ser3 and ser4 if they are not there yet."""
    extra = ["ser3", "ser4"]
    have = ssh(lab, "ls /dev").stdout.split()
    if all(n in have for n in extra):
        return
    units = " ".join(f"-u{n[-1]} {PORTS[n]['iobase']:x},{PORTS[n]['irq']}" for n in extra)
    # Redirected and backgrounded so that ssh returns; the driver keeps running.
    ssh(lab, f"devc-ser8250 {units} </dev/null >/dev/null 2>&1 &")
    for _ in range(20):
        have = ssh(lab, "ls /dev").stdout.split()
        if all(n in have for n in extra):
            return
        time.sleep(0.5)
    raise RuntimeError(f"QNX did not create /dev/{', /dev/'.join(extra)}")


def up(lab, log=print):
    if running(lab):
        log(f"VM already running (pid {running(lab)})")
    else:
        r = subprocess.run(qemu_command(lab), capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"QEMU did not start: {r.stderr.strip()} (another VM on these ports? qsl down, "
                               f"or set tcp_base/ssh_port in [vm])")
        log(f"VM started (pid {running(lab)}), waiting for QNX…")
        wait_ssh(lab)
    start_drivers(lab)
    for name in lab.ports:
        log(f"  /dev/{name}  <->  127.0.0.1:{lab.tcp_port(name)}  ({lab.ports[name]['kind']})")
    log(f"  ssh -p {lab.ssh_port} root@127.0.0.1")


def down(lab):
    pid = running(lab)
    if pid:
        os.kill(pid, 15)
        for _ in range(50):
            if not running(lab):
                break
            time.sleep(0.1)
    return pid


def upload(lab, paths):
    if paths:
        missing = [p for p in paths if not os.path.exists(p)]
        if missing:
            raise RuntimeError(f"upload: no file {', '.join(missing)} (build it first: qnx/build.sh)")
        # Into a staging directory, then renamed over /tmp/NAME: a program still running from
        # the previous lab keeps its old file (writing over a running executable fails).
        ssh(lab, "mkdir -p /tmp/.qsl-upload")
        r = subprocess.run(["scp", *SSH_OPTS, "-P", str(lab.ssh_port), *paths, "root@127.0.0.1:/tmp/.qsl-upload/"],
                           capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError(f"upload to QNX failed: {r.stderr.strip()}")
        names = " ".join(quote(os.path.basename(p)) for p in paths)
        r = ssh(lab, f"cd /tmp/.qsl-upload && for f in {names}; do mv -f \"$f\" /tmp/\"$f\" || exit 1; done")
        if r.returncode:
            raise RuntimeError(f"upload to QNX failed: {r.stderr.strip()}")


def quote(s):
    return shlex.quote(s)
