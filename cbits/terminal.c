#include <sys/ioctl.h>
#include <unistd.h>

/* The number of columns of the terminal on standard output, or 0 when it is
   not a terminal or does not say. */
int shisan_terminal_width(void)
{
    struct winsize size;

    if (!isatty(STDOUT_FILENO))
        return 0;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &size) != 0)
        return 0;
    return size.ws_col;
}
