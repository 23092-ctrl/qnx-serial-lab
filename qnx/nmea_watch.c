/*
 * Reads a GPS receiver (NMEA 0183) from QNX and reports what navigation must not miss: bad
 * checksums, a lost fix, a silent receiver.
 *
 *   nmea_watch [port] [seconds]       (default /dev/ser2, 20 s)
 *
 * It asks the receiver for 5 fixes per second ($PMTK220,200) and checks the acknowledgement.
 * It ends with one line of counts, which a qsl lab checks.
 */
#include <stdlib.h>
#include <string.h>

#include "serial.h"

static int checksum_ok(const char *s)
{
	const char *star = strchr(s, '*');
	unsigned c = 0;
	if (s[0] != '$' || !star || strlen(star) < 3)
		return 0;
	for (const char *p = s + 1; p < star; p++)
		c ^= (unsigned char)*p;
	return c == strtoul(star + 1, NULL, 16);
}

int main(int argc, char **argv)
{
	const char *path = argc > 1 ? argv[1] : "/dev/ser2";
	double seconds = argc > 2 ? atof(argv[2]) : 20;
	int fd = serial_open(path, B9600);
	int good = 0, rmc = 0, bad = 0, silences = 0, fix_lost = 0, acked = 0;
	int fix = -1, silent = 0;
	char line[128];
	size_t len = 0;

	if (fd < 0)
		return 2;
	const char cmd[] = "$PMTK220,200*2C\r\n";
	write(fd, cmd, sizeof(cmd) - 1);

	double t0 = now_s(), last = t0;
	while (now_s() - t0 < seconds) {
		char buf[256];
		int n = read(fd, buf, sizeof(buf)); /* returns after at most 100 ms */
		double t = now_s() - t0;
		if (n <= 0) {
			if (!silent && now_s() - last > 1.0) {
				silent = 1;
				silences++;
				printf("[%5.2f s] GPS SILENT for 1 s\n", t);
			}
			continue;
		}
		if (silent)
			printf("[%5.2f s] GPS back\n", t);
		silent = 0;
		last = now_s();
		for (int i = 0; i < n; i++) {
			char c = buf[i];
			if (c == '$')
				len = 0; /* resynchronise on a sentence start */
			if (c != '\r' && c != '\n') {
				if (len < sizeof(line) - 1)
					line[len++] = c;
				continue;
			}
			if (!len)
				continue;
			line[len] = 0;
			len = 0;
			if (!checksum_ok(line)) {
				bad++;
				printf("[%5.2f s] bad checksum, sentence dropped\n", t);
				continue;
			}
			good++;
			if (!strncmp(line, "$PMTK001,220,3", 14)) {
				acked = 1;
				printf("[%5.2f s] receiver acknowledged 5 Hz\n", t);
			} else if (!strncmp(line, "$GPRMC,", 7)) {
				rmc++;
				const char *f = strchr(line + 7, ',');
				int ok = f && f[1] == 'A';
				if (ok != fix) {
					if (!ok && fix == 1)
						fix_lost++;
					printf("[%5.2f s] %s\n", t, ok ? "FIX acquired" : "FIX LOST");
				}
				fix = ok;
			}
		}
	}
	printf("sentences: %d (rmc %d), bad checksum: %d, silences: %d, fix lost: %d, rate ack: %s\n", good, rmc, bad,
	       silences, fix_lost, acked ? "yes" : "no");
	close(fd);
	return 0;
}
