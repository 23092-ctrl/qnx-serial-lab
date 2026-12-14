"""A cellular modem answering AT commands (the 3GPP TS 27.007 subset embedded code uses most).

    AT            OK                          ATE0 / ATE1   echo off / on (on at power-up)
    ATI           model, then OK              AT+CGMI       manufacturer, then OK
    AT+CSQ        +CSQ: <rssi>,99             AT+CREG?      +CREG: 0,<stat> (2 searching, 1 registered)
    AT+CMGF=1     text mode for SMS           AT+CMGS="<n>" prompt "> ", text, Ctrl-Z → +CMGS: <mr>
    ATD<n>;       voice call: OK, or NO CARRIER before registration
    anything else ERROR

Replies use the usual framing, "\\r\\n<text>\\r\\n". The modem registers on the network
`register_after` seconds after power-up, so a program must wait for +CREG: 0,1 as on real
hardware; `lose_network` = [[start, end], …] drops the registration for a while.
"""
from .base import Device


class Modem(Device):
    kind = "modem"

    @classmethod
    def options(cls):
        return {"model": "QSL-M1", "manufacturer": "qnx-serial-lab", "rssi": 18, "register_after": 3.0,
                "lose_network": [], "reply_ms": 20}

    def __init__(self, **options):
        super().__init__(**options)
        self.echo = True
        self.text_mode = False
        self.rx = b""
        self.pending = []  # (due, bytes)
        self.sms_to = None  # number while the SMS text is being typed
        self.sms_count = 0

    def registered(self, now):
        if now < self.opts["register_after"]:
            return False
        return not any(a <= now < b for a, b in self.opts["lose_network"])

    def say(self, now, *lines):
        out = b"".join(b"\r\n" + l.encode() + b"\r\n" for l in lines)
        self.pending.append((now + self.opts["reply_ms"] / 1000, out))

    def receive(self, data, now):
        # Echo is per command, with the setting in force when it is read: "ATE0\rAT\r" echoes
        # the ATE0 but not the AT, as on a real modem.
        self.rx += data
        while True:
            if self.sms_to is not None:
                # SMS text: up to Ctrl-Z (send) or Esc (cancel).
                end = next((i for i, b in enumerate(self.rx) if b in (0x1A, 0x1B)), None)
                if end is None:
                    return
                text, key, self.rx = self.rx[:end], self.rx[end], self.rx[end + 1:]
                if self.echo:
                    self.pending.append((now, text))
                if key == 0x1B:
                    self.say(now, "OK")
                elif not self.registered(now):
                    self.say(now, "+CMS ERROR: 331")  # no network service
                else:
                    self.sms_count += 1
                    self.note(now, f"SMS to {self.sms_to}: {text.decode(errors='replace')!r}")
                    self.say(now, f"+CMGS: {self.sms_count}", "OK")
                self.sms_to = None
                continue
            if b"\r" not in self.rx:
                return
            line, self.rx = self.rx.split(b"\r", 1)
            lf = len(self.rx) - len(self.rx.lstrip(b"\n"))
            if self.echo:
                self.pending.append((now, line + b"\r" + b"\n" * lf))
            self.rx = self.rx[lf:]
            self.command(line.decode(errors="replace").strip(), now)

    def command(self, cmd, now):
        c = cmd.upper()
        if not c:
            return
        if not c.startswith("AT"):
            self.say(now, "ERROR")
        elif c == "AT":
            self.say(now, "OK")
        elif c in ("ATE0", "ATE1"):
            self.echo = c == "ATE1"
            self.say(now, "OK")
        elif c == "ATI":
            self.say(now, self.opts["model"], "OK")
        elif c == "AT+CGMI":
            self.say(now, self.opts["manufacturer"], "OK")
        elif c == "AT+CSQ":
            rssi = self.opts["rssi"] if self.registered(now) else 99
            self.say(now, f"+CSQ: {rssi},99", "OK")
        elif c == "AT+CREG?":
            self.say(now, f"+CREG: 0,{1 if self.registered(now) else 2}", "OK")
        elif c.startswith("AT+CMGF="):
            self.text_mode = c.endswith("1")
            self.say(now, "OK")
        elif c.startswith("AT+CMGS="):
            if not self.text_mode:
                self.say(now, "+CMS ERROR: 302")  # operation not allowed (PDU mode)
                return
            self.sms_to = cmd[8:].strip('"')
            self.pending.append((now + self.opts["reply_ms"] / 1000, b"\r\n> "))
        elif c.startswith("ATD") and c.endswith(";"):
            self.say(now, "OK" if self.registered(now) else "NO CARRIER")
        else:
            self.say(now, "ERROR")

    def poll(self, now):
        out = b"".join(d for t, d in self.pending if t <= now)
        self.pending = [(t, d) for t, d in self.pending if t > now]
        return out
