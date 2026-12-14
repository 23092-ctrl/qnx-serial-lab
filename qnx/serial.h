/* Opening a QNX serial port raw, with POSIX termios only. */
#ifndef SERIAL_H
#define SERIAL_H
#include <fcntl.h>
#include <stdio.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

static int serial_open(const char *path, speed_t baud)
{
	int fd = open(path, O_RDWR | O_NOCTTY);
	struct termios t;

	if (fd < 0 || tcgetattr(fd, &t) < 0) {
		perror(path);
		return -1;
	}
	cfmakeraw(&t);
	t.c_cflag |= CLOCAL | CREAD;
	t.c_cc[VMIN] = 0;   /* read() returns what has arrived… */
	t.c_cc[VTIME] = 1;  /* …after at most 100 ms */
	cfsetispeed(&t, baud);
	cfsetospeed(&t, baud);
	if (tcsetattr(fd, TCSANOW, &t) < 0) {
		perror("tcsetattr");
		return -1;
	}
	tcflush(fd, TCIOFLUSH);
	return fd;
}

static double now_s(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return ts.tv_sec + ts.tv_nsec / 1e9;
}
#endif
