#include <stdio.h>
#include <termios.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 2) {
        return 1;
    }

    struct termios terminal;
    if (tcgetattr(STDIN_FILENO, &terminal) == -1) {
        perror("tcgetattr");
        return 1;
    }
    cfmakeraw(&terminal);
    if (tcsetattr(STDIN_FILENO, TCSANOW, &terminal) == -1) {
        perror("tcsetattr");
        return 1;
    }

    FILE *capture = fopen(argv[1], "wb");
    if (capture == NULL) {
        perror("fopen");
        return 1;
    }

    unsigned char buffer[256];
    ssize_t length;
    while ((length = read(STDIN_FILENO, buffer, sizeof(buffer))) > 0) {
        size_t size = (size_t)length;
        if (fwrite(buffer, 1, size, capture) != size || fflush(capture) == EOF) {
            perror("capture input");
            fclose(capture);
            return 1;
        }
    }

    fclose(capture);
    return length < 0;
}
