/*
 * Polls a Modbus RTU temperature sensor from QNX, the way a controller would, and reports
 * every fault it sees: no answer, a bad CRC, an exception.
 *
 *   modbus_poll [port] [seconds]       (default /dev/ser3, 15 s)
 *
 * Every 200 ms: read holding registers 0..2 of slave 1 (temperature, pressure, status).
 * Once, at the start: write 25.0 °C to the setpoint (register 10). It ends with one line of
 * counts, which a qsl lab checks.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "serial.h"

static uint16_t crc16(const uint8_t *p, size_t n)
{
	uint16_t c = 0xFFFF;
	while (n--) {
		c ^= *p++;
		for (int k = 0; k < 8; k++)
			c = (c & 1) ? (c >> 1) ^ 0xA001 : c >> 1;
	}
	return c;
}

static void put_crc(uint8_t *f, size_t n)
{
	uint16_t c = crc16(f, n);
	f[n] = c & 0xFF;
	f[n + 1] = c >> 8;
}

/* Reads one reply of `want` bytes (or a 5-byte exception) within `timeout` s. */
static int read_reply(int fd, uint8_t *buf, int want, double timeout)
{
	int got = 0;
	double end = now_s() + timeout;
	while (got < want && now_s() < end) {
		int n = read(fd, buf + got, want - got);
		if (n > 0)
			got += n;
		/* An exception reply is 5 bytes: function | 0x80, code, CRC. */
		if (got >= 5 && (buf[1] & 0x80))
			return 5;
	}
	return got;
}

int main(int argc, char **argv)
{
	const char *path = argc > 1 ? argv[1] : "/dev/ser3";
	double seconds = argc > 2 ? atof(argv[2]) : 15;
	int fd = serial_open(path, B9600);
	int requests = 0, ok = 0, timeouts = 0, bad_crc = 0, exceptions = 0;
	uint8_t r[16];

	if (fd < 0)
		return 2;

	/* Write the setpoint: function 06, register 10, 250 (25.0 °C). The reply echoes it. */
	uint8_t w[8] = { 1, 6, 0, 10, 0, 250 };
	put_crc(w, 6);
	write(fd, w, 8);
	int n = read_reply(fd, r, 8, 0.3);
	printf("setpoint 25.0 °C: %s\n", n == 8 && !memcmp(r, w, 8) ? "acknowledged" : "NOT acknowledged");

	double t0 = now_s(), next = t0;
	while (now_s() - t0 < seconds) {
		while (now_s() < next)
			usleep(1000);
		next += 0.2;
		uint8_t q[8] = { 1, 3, 0, 0, 0, 3 };
		put_crc(q, 6);
		tcflush(fd, TCIFLUSH); /* forget the tail of a garbled reply */
		write(fd, q, 8);
		requests++;
		n = read_reply(fd, r, 11, 0.3);
		double t = now_s() - t0;
		if (n == 0) {
			timeouts++;
			printf("[%5.2f s] no answer (timeout)\n", t);
			continue;
		}
		if (n == 5) {
			if (crc16(r, 3) == (r[3] | r[4] << 8)) {
				exceptions++;
				printf("[%5.2f s] exception %d\n", t, r[2]);
			} else {
				bad_crc++;
				printf("[%5.2f s] bad CRC, reply dropped\n", t);
			}
			continue;
		}
		if (n < 11 || crc16(r, 9) != (r[9] | r[10] << 8) || r[0] != 1 || r[1] != 3 || r[2] != 6) {
			bad_crc++;
			printf("[%5.2f s] bad or short reply (%d bytes), dropped\n", t, n);
			continue;
		}
		ok++;
		int temp = r[3] << 8 | r[4], press = r[5] << 8 | r[6], status = r[7] << 8 | r[8];
		if (ok % 10 == 1)
			printf("[%5.2f s] %.1f °C  %d hPa  status %d\n", t, temp / 10.0, press, status);
	}
	printf("requests: %d, ok: %d, timeouts: %d, bad crc: %d, exceptions: %d\n", requests, ok, timeouts, bad_crc,
	       exceptions);
	close(fd);
	return 0;
}
