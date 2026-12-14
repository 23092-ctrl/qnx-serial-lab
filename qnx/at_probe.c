/*
 * Talks to a cellular modem over AT commands from QNX, the way a telemetry unit does at boot:
 * echo off, wait for network registration, read the signal, send an SMS, then watch the link
 * and report a lost network or a modem that stops answering.
 *
 *   at_probe [port] [seconds]       (default /dev/ser4, 20 s)
 *
 * It ends with one line of counts, which a qsl lab checks.
 */
#include <stdlib.h>
#include <string.h>

#include "serial.h"

static int fd;

/* Sends `cmd` and collects the reply lines until a final result code or `timeout` s.
 * Returns 1 for OK, 0 for an error result, -1 for no answer. Lines go into `info`. */
static int at(const char *cmd, char *info, size_t len, double timeout)
{
	char line[256];
	size_t n = 0;
	double end = now_s() + timeout;

	if (info)
		info[0] = 0;
	tcflush(fd, TCIFLUSH);
	write(fd, cmd, strlen(cmd));
	write(fd, "\r", 1);
	while (now_s() < end) {
		char c;
		if (read(fd, &c, 1) != 1)
			continue;
		if (c == '>' && !strncmp(cmd, "AT+CMGS", 7))
			return 1; /* the SMS text prompt */
		if (c != '\n') {
			if (c != '\r' && n < sizeof(line) - 1)
				line[n++] = c;
			continue;
		}
		line[n] = 0;
		n = 0;
		if (!line[0] || !strcmp(line, cmd)) /* blank or our own echo */
			continue;
		if (!strcmp(line, "OK"))
			return 1;
		if (!strcmp(line, "ERROR") || !strncmp(line, "+CMS ERROR", 10) || !strcmp(line, "NO CARRIER")) {
			if (info)
				snprintf(info, len, "%s", line);
			return 0;
		}
		if (info && !info[0])
			snprintf(info, len, "%s", line);
	}
	return -1;
}

int main(int argc, char **argv)
{
	const char *path = argc > 1 ? argv[1] : "/dev/ser4";
	double seconds = argc > 2 ? atof(argv[2]) : 20;
	char info[256];
	int lost = 0, silent = 0, registered = 0, sms_ok = 0, rssi = -1;

	fd = serial_open(path, B115200);
	if (fd < 0)
		return 2;
	double t0 = now_s();
	printf("ATE0: %s\n", at("ATE0", NULL, 0, 1.0) == 1 ? "OK" : "no answer");
	if (at("ATI", info, sizeof(info), 1.0) == 1)
		printf("modem: %s\n", info);

	/* Wait for registration: +CREG: 0,1 (home network). */
	double reg_at = -1;
	while (now_s() - t0 < 10) {
		if (at("AT+CREG?", info, sizeof(info), 1.0) == 1 && strstr(info, "+CREG: 0,1")) {
			reg_at = now_s() - t0;
			break;
		}
		usleep(500000);
	}
	if (reg_at < 0) {
		printf("not registered after 10 s\n");
	} else {
		registered = 1;
		printf("[%5.2f s] registered on the network\n", reg_at);
		if (at("AT+CSQ", info, sizeof(info), 1.0) == 1)
			sscanf(info, "+CSQ: %d", &rssi);
		printf("signal: rssi %d (%d dBm)\n", rssi, rssi >= 0 && rssi < 99 ? -113 + 2 * rssi : 0);
		at("AT+CMGF=1", NULL, 0, 1.0);
		if (at("AT+CMGS=\"+15195550100\"", NULL, 0, 2.0) == 1) {
			const char msg[] = "unit 7: position ok\x1a";
			write(fd, msg, sizeof(msg) - 1);
			info[0] = 0;
			/* The reply to the text: +CMGS: <ref> then OK. */
			int r = at("", info, sizeof(info), 5.0);
			sms_ok = r == 1 && !strncmp(info, "+CMGS:", 6);
			printf("SMS: %s\n", sms_ok ? info : "NOT sent");
		}
	}

	/* Watch the link: registration every 500 ms, a modem that stops answering. */
	int was = registered, quiet = 0;
	while (now_s() - t0 < seconds) {
		int r = at("AT+CREG?", info, sizeof(info), 1.0);
		double t = now_s() - t0;
		if (r < 0) {
			if (!quiet)
				printf("[%5.2f s] MODEM NOT ANSWERING\n", t);
			silent += !quiet;
			quiet = 1;
			continue;
		}
		if (quiet)
			printf("[%5.2f s] modem back\n", t);
		quiet = 0;
		int now_reg = r == 1 && strstr(info, "+CREG: 0,1") != NULL;
		if (was && !now_reg) {
			lost++;
			printf("[%5.2f s] NETWORK LOST (%s)\n", t, info);
		} else if (!was && now_reg && registered) {
			printf("[%5.2f s] network back\n", t);
		}
		was = now_reg;
		usleep(500000);
	}
	printf("registered: %s, rssi: %d, sms: %s, network lost: %d, not answering: %d\n", registered ? "yes" : "no",
	       rssi, sms_ok ? "sent" : "no", lost, silent);
	close(fd);
	return 0;
}
